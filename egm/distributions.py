"""Plot stored HLT variables directly from matched ROOT ntuples."""
import json
import os
from pathlib import Path
import re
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


def region_definitions(requested, ntuplizer):
    if requested is None:
        return {"inclusive": dict(id=None, abs_eta_min=0., abs_eta_max=ntuplizer["selection"]["abs_eta_max"])}
    available = ntuplizer["selection"].get("regions", {})
    if not requested or any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name)
                            or name not in available for name in requested):
        raise ValueError("Requested detector regions are absent from this ntuple; produce the barrel/endcap campaign first")
    return {name: available[name] for name in requested}


def accumulate_histograms(result, arrays, mask, weights, variables, edges, undefined_policy, source, label):
    weights = weights[mask]
    result["selected"] += int(mask.sum())
    result["sumw"] += float(weights.sum())
    for variable in variables:
        hist = result["histograms"][variable]
        variable_weights = weights
        components = ["s_major", "s_minor"] if variable == "shape_asymmetry" else [variable]
        for name in components:
            if name + "_valid" in arrays and not (arrays[name + "_valid"][mask] == 1).all():
                raise ValueError(f"Invalid applicable feature mask: {label}/{name} in {source}")
        if variable == "shape_asymmetry":
            major, minor = arrays["s_major"][mask], arrays["s_minor"][mask]
            values, defined = shape_asymmetry(major, minor)
            excluded = int((~defined).sum())
            if excluded:
                index = np.flatnonzero(~defined)[0]
                detail = (f"{label}: s_major + s_minor <= 0 in {source}; "
                          f"example s_major={major[index]:g}, s_minor={minor[index]:g}")
                if undefined_policy == "error":
                    raise ValueError(f"Undefined shape asymmetry: {detail}")
                if hist["excluded"] == 0:
                    hist["first_excluded"] = dict(source=source, s_major=float(major[index]), s_minor=float(minor[index]))
                    print(f"WARNING: {detail}; excluded only from shape_asymmetry", flush=True)
                hist["excluded"] += excluded
                hist["excluded_sumw"] += float(weights[~defined].sum())
            variable_weights = weights[defined]
        else:
            values = arrays[variable][mask]
        values_sumw, squared, under, over = histogram(values, variable_weights, edges[variable])
        hist["entries"] += len(values)
        hist["normalization_sumw"] += float(variable_weights.sum())
        hist["sumw"] += values_sumw
        hist["sumw2"] += squared
        hist["underflow"] += under
        hist["overflow"] += over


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
    requested = cfg.get("regions")
    group_variables = requested if requested is not None else {"inclusive": list(variables)}
    if (not isinstance(group_variables, dict) or not group_variables or
            any(not isinstance(names, list) or not names or len(set(names)) != len(names) or
                any(name not in variables for name in names) for names in group_variables.values())):
        raise ValueError("regions must map each detector region to a list of configured variables")
    used_variables = set().union(*map(set, group_variables.values()))
    required = {"pt", "matched_gen_index", "match_gen_fiducial", "match_llp", "match_prompt"}
    required |= used_variables - {"shape_asymmetry"}
    if "shape_asymmetry" in used_variables:
        required |= {"s_major", "s_minor"}
    if requested is not None:
        required.add("region")
    if not inputs or len(inputs) != len(set(inputs)):
        raise ValueError("Supply distinct ntuple ROOT files")
    groups, jobs, contract = {name: {} for name in group_variables}, set(), None
    with tempfile.TemporaryDirectory(prefix="egm-plot-input-") as scratch:
        for source in inputs:
            path = Path(scratch) / "ntuple.root"
            copy_input(source, path)
            with uproot.open(path) as root:
                metadata = json.loads(root["egm/metadata"].member("fTitle"))
                if metadata.get("schema_version") not in {2, 3}:
                    raise ValueError(f"Expected a ntuple with stored gen matching: {source}")
                definitions = region_definitions(requested, metadata["ntuplizer"])
                identity = (metadata["fingerprint"], metadata["job_id"])
                if identity in jobs:
                    raise ValueError(f"Duplicate ntuple job: {identity}")
                jobs.add(identity)
                current = dict(ntuplizer=metadata["ntuplizer"], release=metadata["cmssw"]["release"],
                               provenance=metadata["cmssw"]["provenance"], schema_version=metadata["schema_version"],
                               replay=metadata["cmssw"].get("replay"), synthetic=metadata.get("synthetic", False))
                if contract is not None and contract != current:
                    raise ValueError("Ntuples use different reconstruction, selection, matching, or variable definitions")
                contract = current
                name, sample = metadata["sample"], metadata["sample_config"]
                for region, names in group_variables.items():
                    for variable in names:
                        for component in (["s_major", "s_minor"] if variable == "shape_asymmetry" else [variable]):
                            applicable = metadata["ntuplizer"].get("map_regions", {}).get(component)
                            if applicable and region not in applicable:
                                raise ValueError(f"{component} is not defined for region {region}")
                    if name not in groups[region]:
                        groups[region][name] = dict(config=sample, fingerprint=metadata["fingerprint"], events=0,
                            objects=0, selected=0, sumw=0., files=[], histograms={
                                v: dict(sumw=np.zeros(len(edges[v])-1), sumw2=np.zeros(len(edges[v])-1),
                                        underflow=0, overflow=0, entries=0, excluded=0, excluded_sumw=0., normalization_sumw=0.)
                                for v in names})
                    result = groups[region][name]
                    if result["config"] != sample or result["fingerprint"] != metadata["fingerprint"]:
                        raise ValueError(f"Mixed production definitions for sample {name}")
                    result["files"].append(source)
                branches = required.copy()
                if metadata["schema_version"] == 3:
                    branches |= {v + "_valid" for v in required if v in metadata["ntuplizer"]["maps"]}
                tree = root["egm/Events"]
                missing = (branches | {"gen_weight"}) - set(tree.keys())
                if missing:
                    raise ValueError(f"Missing stored branches in {source}: {sorted(missing)}")
                for chunk in tree.iterate(expressions=sorted(branches | {"gen_weight"}), step_size="20 MB", library="ak"):
                    arrays = {key: ak.to_numpy(ak.flatten(chunk[key])) for key in branches}
                    if requested is not None and not np.isin(arrays["region"],
                            [r["id"] for r in metadata["ntuplizer"]["selection"]["regions"].values()]).all():
                        raise ValueError(f"Unknown stored detector region in {source}")
                    truth_mask = selected_objects(arrays, sample)
                    weights = ak.to_numpy(ak.flatten(ak.broadcast_arrays(chunk.gen_weight, chunk.pt)[0]))
                    weights = np.abs(weights) if cfg["weights"] == "absolute" else np.ones_like(weights)
                    if not np.isfinite(weights).all() or (weights < 0).any():
                        raise ValueError(f"Nonfinite or negative plot weights for {name} in {source}")
                    for region, names in group_variables.items():
                        region_id = definitions[region]["id"]
                        region_mask = np.ones_like(truth_mask) if region_id is None else arrays["region"] == region_id
                        mask = truth_mask & region_mask
                        result = groups[region][name]
                        result["events"] += len(chunk)
                        result["objects"] += int(region_mask.sum())
                        accumulate_histograms(result, arrays, mask, weights, names, edges, undefined_policy, source, name)
            path.unlink()
    for region, samples in groups.items():
        validate_histograms(samples, region)

    os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "egm-matplotlib"))
    import matplotlib
    matplotlib.use("Agg")
    with output_workspace(output) as out:
        for region, samples in groups.items():
            destination = out / region if requested is not None else out
            destination.mkdir(exist_ok=True)
            draw_distributions(samples, cfg, {v: variables[v] for v in group_variables[region]}, edges,
                               contract, definitions[region], region, destination)
        for samples in groups.values():
            for result in samples.values():
                for hist in result["histograms"].values():
                    for key in ["sumw", "sumw2"]:
                        hist[key] = hist[key].tolist()
        content = dict(config=cfg, contract=contract, edges={name: values.tolist() for name, values in edges.items()},
                       normalization="Per-sample, per-region, per-variable unit area over defined entries, including tails; not a cross-section or trigger rate")
        if requested is None:
            content["samples"] = groups["inclusive"]
        else:
            content["regions"] = {r: dict(selection=definitions[r], samples=s) for r, s in groups.items()}
        write_json(out / "distributions.json", content)
    print(f"Variable plots: {output}")


def validate_histograms(samples, region):
    if {s["config"]["role"] for s in samples.values()} != {"signal", "background"}:
        raise ValueError("Supply both signal and background ntuples")
    for name, result in samples.items():
        if result["sumw"] <= 0:
            print(f"WARNING: {region}/{name}: no positive-weight selected objects", flush=True)
        for variable, hist in result["histograms"].items():
            if hist["excluded"]:
                print(f"WARNING: {name}/{variable}: excluded {hist['excluded']}/{result['selected']} objects "
                      f"({hist['excluded'] / result['selected']:.2%}); "
                      f"excluded sumw={hist['excluded_sumw']:g}, defined sumw={hist['normalization_sumw']:g}",
                      flush=True)


def cms_figure(cfg, contract, region, region_spec, *, truth=False):
    """Label the reco or truth acceptance using the ntuple's selection."""
    import matplotlib.pyplot as plt
    import mplhep as hep

    ntuplizer = contract["ntuplizer"]
    pt_min = ntuplizer["selection"]["pt_min"]
    eta_min, eta_max = region_spec["abs_eta_min"], region_spec["abs_eta_max"]
    lower = rf"{eta_min:g} \leq " if eta_min else ""
    pt, eta = r"p_{\mathrm{T}}", r"\eta_{\mathrm{SC}}"
    if truth:
        pt += r"^{\mathrm{gen}}"
        projected = ntuplizer["matching"].get("direction") in {"calorimeter", "ecal_barrel"}
        eta = r"\eta_{\mathrm{calo}}^{\mathrm{gen}}" if projected else r"\eta^{\mathrm{gen}}"
    pt_cut = rf"${pt} > {pt_min:g}\,\mathrm{{GeV}}$"
    eta_cut = rf"${lower}|{eta}| < {eta_max:g}$"

    fig, ax = plt.subplots()
    fig.subplots_adjust(left=0.15, right=0.96, bottom=0.13, top=0.86 if contract["synthetic"] else 0.91)
    if contract["synthetic"]:
        fig.suptitle("SYNTHETIC SOFTWARE TEST", color="darkred", fontsize=15)
    hep.cms.label(ax=ax, data=False, loc=0, rlabel=cfg.get("cms_right_label", ""), fontsize=21)
    ax.text(0.035, 0.965, region.capitalize(), transform=ax.transAxes, va="top", weight="bold", fontsize=20)
    ax.text(0.035, 0.91, f"{pt_cut}\n{eta_cut}", transform=ax.transAxes,
            va="top", fontsize=18, linespacing=1.4)
    return fig, ax


def draw_distributions(samples, cfg, variables, edges, contract, region_spec, region, out):
    import matplotlib.pyplot as plt
    import mplhep as hep

    with plt.style.context(hep.style.CMS):
        for variable, spec in variables.items():
            fig, ax = cms_figure(cfg, contract, region, region_spec)

            peak, smallest = 0., 1.
            for name, result in samples.items():
                style = cfg.get("samples", {}).get(name, {})
                label = style.get("label", name)
                line = dict(color=style.get("color"), linewidth=2.5,
                            linestyle="-" if result["config"]["role"] == "signal" else "--")
                hist = result["histograms"][variable]
                if hist["normalization_sumw"] <= 0:
                    ax.plot([], [], label=f"{label} (empty)", **line)
                    continue
                fraction = hist["sumw"] / hist["normalization_sumw"]
                ax.stairs(fraction, edges[variable], label=label, **line)
                peak = max(peak, fraction.max())
                smallest = min(smallest, fraction[fraction > 0].min())

            has_excluded = any(s["histograms"][variable]["excluded"] for s in samples.values())
            ax.set(xlabel=spec.get("label", variable),
                   ylabel=f"Fraction of {'defined' if has_excluded else 'selected'} objects / bin",
                   xlim=(edges[variable][0], edges[variable][-1]))
            ax.legend(loc="upper right", fontsize=17, labelspacing=0.3, borderaxespad=0.65)

            # Keep the same headroom for the legend on both scales.
            height = 0.72
            peak = peak or 1.
            floor = min(smallest / 2, peak / 10)
            for scale in cfg.get("y_scales", ["linear", "log"]):
                ax.set_yscale(scale)
                if scale == "log":
                    ax.set_ylim(floor, floor * (peak / floor) ** (1 / height))
                else:
                    ax.set_ylim(0, peak / height)
                for suffix in ["png", "pdf"]:
                    fig.savefig(out / f"{variable}_{scale}.{suffix}", dpi=160)
            plt.close(fig)
