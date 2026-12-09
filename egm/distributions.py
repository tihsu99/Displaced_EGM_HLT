"""Plot stored HLT variables directly from matched ROOT ntuples."""
import json
import os
from pathlib import Path
import tempfile

import numpy as np


def selected_objects(arrays, sample):
    """Signal uses its stored truth match; background retains every stored object."""
    if sample["role"] == "background":
        return np.ones(len(arrays["pt"]), dtype=bool)
    if sample["role"] != "signal" or sample["truth"] not in {"prompt", "llp"}:
        raise ValueError("Signal samples require prompt or llp truth")
    mask = (arrays["matched_gen_index"] >= 0) & (arrays["match_gen_fiducial"] != 0)
    if sample["truth"] == "llp":
        return mask & (arrays["match_llp"] != 0)
    return mask & (arrays["match_prompt"] != 0) & (arrays["match_llp"] == 0)


def histogram(values, weights, edges):
    values, weights, edges = (np.asarray(x, dtype=float) for x in (values, weights, edges))
    if len(edges) < 2 or not np.isfinite(edges).all() or not (np.diff(edges) > 0).all():
        raise ValueError("Histogram edges must be finite and strictly increasing")
    if values.shape != weights.shape or not np.isfinite(values).all() or not np.isfinite(weights).all() or (weights < 0).any():
        raise ValueError("Histogram values and nonnegative weights must be finite and aligned")
    # Fold tails into edge bins; normalization includes every selected object.
    clipped = np.clip(values, edges[0], edges[-1])
    sumw = np.histogram(clipped, bins=edges, weights=weights)[0]
    sumw2 = np.histogram(clipped, bins=edges, weights=weights**2)[0]
    return sumw, sumw2, int((values < edges[0]).sum()), int((values > edges[-1]).sum())


def bin_edges(spec):
    if "edges" in spec:
        edges = np.asarray(spec["edges"], dtype=float)
    else:
        count = spec["bins"]
        if not isinstance(count, int) or count < 1:
            raise ValueError("bins must be a positive integer")
        edges = np.linspace(spec["min"], spec["max"], count + 1)
    histogram([], [], edges)
    return edges


def shape_asymmetry(major, minor):
    major, minor = (np.asarray(x, dtype=float) for x in (major, minor))
    if major.shape != minor.shape or not np.isfinite(major).all() or not np.isfinite(minor).all():
        raise ValueError("s_major and s_minor must be finite and aligned")
    total = major + minor
    defined = total > 0
    return (major[defined] - minor[defined]) / total[defined], defined


def plot_variables(inputs, config, output):
    import awkward as ak
    import uproot
    from .config import read_yaml, write_json
    from .data import copy_input, output_workspace

    cfg = read_yaml(config)
    if cfg["weights"] not in {"absolute", "unit"}:
        raise ValueError("Plot weights must be absolute or unit")
    y_scales = cfg.get("y_scales", ["linear", "log"])
    if (not isinstance(y_scales, list) or not y_scales
            or any(scale not in ("linear", "log") for scale in y_scales)
            or len(set(y_scales)) != len(y_scales)):
        raise ValueError("y_scales must be a nonempty list of distinct linear/log scales")
    variables = cfg["variables"]
    if not variables or any(not name.replace("_", "").isalnum() for name in variables):
        raise ValueError("Configure named plot variables")
    undefined_policy = variables.get("shape_asymmetry", {}).get("undefined", "error")
    if undefined_policy not in {"error", "skip"}:
        raise ValueError("shape_asymmetry.undefined must be error or skip")
    edges = {name: bin_edges(spec) for name, spec in variables.items()}
    required = {"pt", "matched_gen_index", "match_gen_fiducial", "match_llp", "match_prompt"}
    required |= set(variables) - {"shape_asymmetry"}
    if "shape_asymmetry" in variables:
        required |= {"s_major", "s_minor"}
    if not inputs or len(inputs) != len(set(inputs)):
        raise ValueError("Supply distinct ntuple ROOT files")
    samples, jobs, contract = {}, set(), None
    with tempfile.TemporaryDirectory(prefix="egm-plot-input-") as scratch:
        for source in inputs:
            path = Path(scratch) / "ntuple.root"
            copy_input(source, path)
            with uproot.open(path) as root:
                metadata = json.loads(root["egm/metadata"].member("fTitle"))
                if metadata.get("schema_version") != 2:
                    raise ValueError(f"Expected a ntuple with stored gen matching: {source}")
                identity = (metadata["fingerprint"], metadata["job_id"])
                if identity in jobs:
                    raise ValueError(f"Duplicate ntuple job: {identity}")
                jobs.add(identity)
                current = dict(ntuplizer=metadata["ntuplizer"], release=metadata["cmssw"]["release"],
                               provenance=metadata["cmssw"]["provenance"], synthetic=metadata.get("synthetic", False))
                if contract is not None and contract != current:
                    raise ValueError("Ntuples use different reconstruction, selection, matching, or variable definitions")
                contract = current
                name, sample = metadata["sample"], metadata["sample_config"]
                if name not in samples:
                    samples[name] = dict(config=sample, fingerprint=metadata["fingerprint"], events=0,
                                         objects=0, selected=0, sumw=0., files=[], histograms={
                                             variable: dict(sumw=np.zeros(len(bins)-1), sumw2=np.zeros(len(bins)-1),
                                                            underflow=0, overflow=0, entries=0,
                                                            excluded=0, excluded_sumw=0., normalization_sumw=0.)
                                             for variable, bins in edges.items()})
                result = samples[name]
                if result["config"] != sample or result["fingerprint"] != metadata["fingerprint"]:
                    raise ValueError(f"Mixed production definitions for sample {name}")
                result["files"].append(source)
                tree = root["egm/Events"]
                missing = (required | {"gen_weight"}) - set(tree.keys())
                if missing:
                    raise ValueError(f"Missing stored branches in {source}: {sorted(missing)}")
                for chunk in tree.iterate(expressions=sorted(required | {"gen_weight"}), step_size="20 MB", library="ak"):
                    arrays = {key: ak.to_numpy(ak.flatten(chunk[key])) for key in required}
                    mask = selected_objects(arrays, sample)
                    weights = ak.to_numpy(ak.flatten(ak.broadcast_arrays(chunk.gen_weight, chunk.pt)[0]))
                    weights = np.abs(weights) if cfg["weights"] == "absolute" else np.ones_like(weights)
                    weights = weights[mask]
                    if not np.isfinite(weights).all() or (weights < 0).any():
                        raise ValueError(f"Nonfinite or negative plot weights for {name} in {source}")
                    result["events"] += len(chunk)
                    result["objects"] += len(mask)
                    result["selected"] += int(mask.sum())
                    result["sumw"] += float(weights.sum())
                    for variable in variables:
                        hist = result["histograms"][variable]
                        variable_weights = weights
                        if variable == "shape_asymmetry":
                            major, minor = arrays["s_major"][mask], arrays["s_minor"][mask]
                            values, defined = shape_asymmetry(major, minor)
                            excluded = int((~defined).sum())
                            if excluded:
                                index = np.flatnonzero(~defined)[0]
                                detail = (f"{name}: s_major + s_minor <= 0 in {source}; "
                                          f"example s_major={major[index]:g}, s_minor={minor[index]:g}")
                                if undefined_policy == "error":
                                    raise ValueError(f"Undefined shape asymmetry: {detail}")
                                if hist["excluded"] == 0:
                                    hist["first_excluded"] = dict(source=source, s_major=float(major[index]),
                                                                  s_minor=float(minor[index]))
                                    print(f"WARNING: {detail}; excluded only from shape_asymmetry", flush=True)
                                hist["excluded"] += excluded
                                hist["excluded_sumw"] += float(weights[~defined].sum())
                            variable_weights = weights[defined]
                        else:
                            values = arrays[variable][mask]
                        counts, squared, under, over = histogram(values, variable_weights, edges[variable])
                        hist["entries"] += len(values)
                        hist["normalization_sumw"] += float(variable_weights.sum())
                        hist["sumw"] += counts
                        hist["sumw2"] += squared
                        hist["underflow"] += under
                        hist["overflow"] += over
            path.unlink()
    if {s["config"]["role"] for s in samples.values()} != {"signal", "background"}:
        raise ValueError("Supply both signal and background ntuples")
    for name, result in samples.items():
        if result["sumw"] <= 0:
            raise ValueError(f"No positive-weight selected objects for {name}; inspect matching or increase statistics")
        for variable, hist in result["histograms"].items():
            if hist["excluded"]:
                print(f"WARNING: {name}/{variable}: excluded {hist['excluded']}/{result['selected']} objects "
                      f"({hist['excluded'] / result['selected']:.2%}); "
                      f"excluded sumw={hist['excluded_sumw']:g}, defined sumw={hist['normalization_sumw']:g}",
                      flush=True)

    os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "egm-matplotlib"))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with output_workspace(output) as out:
        for variable, spec in variables.items():
            fig, ax = plt.subplots(figsize=(7, 5))
            for name, result in samples.items():
                style = cfg.get("samples", {}).get(name, {})
                hist = result["histograms"][variable]
                if hist["normalization_sumw"] <= 0:
                    ax.plot([], [], label=f"{style.get('label', name)} (no defined positive-weight entries)",
                            color=style.get("color"), linestyle="-" if result["config"]["role"] == "signal" else "--")
                    continue
                fraction = hist["sumw"] / hist["normalization_sumw"]
                ax.stairs(fraction, edges[variable], label=style.get("label", name),
                          color=style.get("color"), linewidth=1.8,
                          linestyle="-" if result["config"]["role"] == "signal" else "--")
            has_excluded = any(s["histograms"][variable]["excluded"] for s in samples.values())
            ax.set(xlabel=spec.get("label", variable),
                   ylabel=f"Fraction of {'defined' if has_excluded else 'selected'} objects / bin",
                   xlim=(edges[variable][0], edges[variable][-1]))
            ax.legend(fontsize=9)
            selection = contract["ntuplizer"]["selection"]
            ax.set_title(f"HLT EGM: pT > {selection['pt_min']:g} GeV, |etaSC| < {selection['abs_eta_max']:g}",
                         loc="right", fontsize=9)
            ax.text(0, 1.01, "CMS Simulation", transform=ax.transAxes, fontsize=12)
            footer = "Signal: truth matched; background: all selected objects. Tails included in edge bins."
            if has_excluded:
                footer += "\nUndefined values excluded from this variable only; each curve normalized to its defined entries."
            fig.text(0.5, 0.01, footer,
                     ha="center", fontsize=8)
            if contract["synthetic"]:
                fig.suptitle("SYNTHETIC SOFTWARE TEST", color="darkred")
            for scale in y_scales:
                ax.set_yscale(scale)
                if not any(s["histograms"][variable]["normalization_sumw"] > 0 for s in samples.values()):
                    # Empty plots still need a positive range for logarithmic ticks.
                    ax.set_ylim((0.1, 1.) if scale == "log" else (0., 1.))
                fig.tight_layout(rect=(0, 0.06 if has_excluded else 0.035, 1, 0.96))
                for suffix in ["png", "pdf"]:
                    fig.savefig(out / f"{variable}_{scale}.{suffix}", dpi=160)
            plt.close(fig)
        for result in samples.values():
            for hist in result["histograms"].values():
                for key in ["sumw", "sumw2"]:
                    hist[key] = hist[key].tolist()
        write_json(out / "distributions.json", dict(config=cfg, contract=contract, samples=samples,
                    edges={name: values.tolist() for name, values in edges.items()},
                    normalization="Per-sample, per-variable unit area over defined entries, including tails; not a cross-section or trigger rate"))
    print(f"Variable plots: {output}")
