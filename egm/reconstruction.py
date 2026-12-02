"""Photon reconstruction efficiency from all stored truth particles, before ID."""
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from .distributions import bin_edges


def photon_population(event, sample, weight_policy):
    """Return fiducial signal photons, including those without a reco candidate."""
    if sample["role"] != "signal" or sample["truth"] not in {"prompt", "llp"}:
        raise ValueError("Reconstruction efficiency requires prompt or LLP signal samples")
    if weight_policy not in {"absolute", "unit"}:
        raise ValueError("Efficiency weights must be absolute or unit")
    names = ["gen_pdg_id", "gen_fiducial", "gen_prompt", "gen_llp",
             "gen_pt", "gen_eta", "gen_vx", "gen_vy", "gen_vz"]
    arrays = {name: np.asarray(event[name]) for name in names}
    size = len(arrays["gen_pdg_id"])
    if any(a.shape != (size,) or not np.isfinite(a).all() for a in arrays.values()):
        raise ValueError("Generator branches must be finite and aligned")
    indices = np.asarray(event["matched_gen_index"])
    if indices.shape != (len(event["pt"]),) or (indices.size and indices.dtype.kind not in "iu"):
        raise ValueError("Matching indices must be integers aligned with reco candidates")
    indices = indices.astype(int)
    if ((indices < -1) | (indices >= size)).any():
        raise ValueError("Matching index is outside the stored generator collection")
    indices = indices[indices >= 0]
    if len(np.unique(indices)) != len(indices):
        raise ValueError("Stored matching is not one-to-one")
    if (np.abs(arrays["gen_pdg_id"][indices]) != 22).any():
        raise ValueError("Expected stored photon matches")
    matched = np.zeros(size, dtype=bool)
    matched[indices] = True
    mask = (np.abs(arrays["gen_pdg_id"]) == 22) & (arrays["gen_fiducial"] != 0)
    if sample["truth"] == "llp":
        mask &= arrays["gen_llp"] != 0
    else:
        mask &= (arrays["gen_prompt"] != 0) & (arrays["gen_llp"] == 0)
    weight = float(event["gen_weight"])
    if not np.isfinite(weight):
        raise ValueError("Nonfinite generator weight")
    values = dict(gen_pt=arrays["gen_pt"], gen_eta=arrays["gen_eta"],
                  gen_lxy=np.hypot(arrays["gen_vx"], arrays["gen_vy"]), gen_abs_z=np.abs(arrays["gen_vz"]))
    return {name: value[mask] for name, value in values.items()}, matched[mask], np.full(
        int(mask.sum()), abs(weight) if weight_policy == "absolute" else 1.0)


def counts(passed, weights):
    passed, weights = np.asarray(passed, dtype=bool), np.asarray(weights, dtype=float)
    if passed.shape != weights.shape or weights.ndim != 1 or not np.isfinite(weights).all() or (weights < 0).any():
        raise ValueError("Efficiency decisions and nonnegative finite weights must be aligned")
    return dict(entries=len(weights), matched=int(passed.sum()), sumw=float(weights.sum()),
                sumw2=float(np.square(weights).sum()), matched_sumw=float(weights[passed].sum()))


def efficiency_interval(statistics):
    """Approximate one-sigma Wilson interval using effective N for positive weights."""
    total, squared = statistics["sumw"], statistics["sumw2"]
    if total <= 0:
        return dict(efficiency=None, low=None, high=None, effective_n=0.0)
    value = float(np.clip(statistics["matched_sumw"] / total, 0, 1))
    neff = total * total / squared
    center = (value + 0.5 / neff) / (1 + 1 / neff)
    half = np.sqrt(value * (1 - value) / neff + 0.25 / neff**2) / (1 + 1 / neff)
    return dict(efficiency=value, low=max(0.0, min(value, float(center - half))),
                high=min(1.0, max(value, float(center + half))), effective_n=neff)


def binned_counts(values, passed, weights, edges):
    values = np.asarray(values, dtype=float)
    passed, weights = np.asarray(passed, dtype=bool), np.asarray(weights, dtype=float)
    counts(passed, weights)
    edges = bin_edges(dict(edges=edges))
    if values.shape != weights.shape or not np.isfinite(values).all():
        raise ValueError("Efficiency coordinates must be finite and aligned with weights")
    # Keep half-open bins and record tails; never fold them into an efficiency bin.
    bins = [counts(passed[(values >= low) & (values < high)], weights[(values >= low) & (values < high)])
            for low, high in zip(edges[:-1], edges[1:])]
    return dict(bins=bins, underflow=int((values < edges[0]).sum()), overflow=int((values >= edges[-1]).sum()))


def plot_reco_efficiency(inputs, config, output):
    import awkward as ak
    import uproot
    from .config import read_yaml, write_json
    from .data import copy_input, output_workspace

    cfg = read_yaml(config)
    if cfg["weights"] not in {"absolute", "unit"}:
        raise ValueError("Efficiency weights must be absolute or unit")
    variables = cfg["variables"]
    if not variables or set(variables) - {"gen_pt", "gen_eta", "gen_lxy", "gen_abs_z"}:
        raise ValueError("Configure gen_pt, gen_eta, gen_lxy or gen_abs_z for reconstruction efficiency")
    edges = {name: bin_edges(spec) for name, spec in variables.items()}
    if not inputs or len(inputs) != len(set(inputs)):
        raise ValueError("Supply distinct signal ntuple ROOT files")
    required = {"pt", "matched_gen_index", "gen_weight", "gen_pdg_id", "gen_fiducial",
                "gen_prompt", "gen_llp", "gen_pt", "gen_eta", "gen_vx", "gen_vy", "gen_vz"}
    samples, jobs, contract = {}, set(), None
    with tempfile.TemporaryDirectory(prefix="egm-efficiency-input-") as scratch:
        for source in inputs:
            path = Path(scratch) / "ntuple.root"
            copy_input(source, path)
            with uproot.open(path) as root:
                metadata = json.loads(root["egm/metadata"].member("fTitle"))
                if metadata.get("schema_version") != 2 or metadata["ntuplizer"]["matching"]["pdg_id"] != 22:
                    raise ValueError("Photon reconstruction efficiency requires schema-2 ntuples with photon matching")
                identity = (metadata["fingerprint"], metadata["job_id"])
                if identity in jobs:
                    raise ValueError(f"Duplicate ntuple job: {identity}")
                jobs.add(identity)
                current = dict(ntuplizer=metadata["ntuplizer"], release=metadata["cmssw"]["release"],
                               provenance=metadata["cmssw"]["provenance"], replay=metadata["cmssw"].get("replay"),
                               synthetic=metadata.get("synthetic", False))
                if contract is not None and contract != current:
                    raise ValueError("Ntuples use different reconstruction, selection or matching definitions")
                contract = current
                name, sample = metadata["sample"], metadata["sample_config"]
                if sample["role"] != "signal" or sample["truth"] not in {"prompt", "llp"}:
                    raise ValueError(f"Supply only prompt/LLP signal samples, not {name}")
                if name not in samples:
                    samples[name] = dict(config=sample, fingerprint=metadata["fingerprint"], files=[], events=0,
                                         zero_candidate_events=0, overall=counts([], []),
                                         histograms={v: binned_counts([], [], [], bins) for v, bins in edges.items()})
                result = samples[name]
                if result["config"] != sample or result["fingerprint"] != metadata["fingerprint"]:
                    raise ValueError(f"Mixed production definitions for sample {name}")
                result["files"].append(source)
                tree = root["egm/Events"]
                missing = required - set(tree.keys())
                if missing:
                    raise ValueError(f"Missing stored branches in {source}: {sorted(missing)}")
                for chunk in tree.iterate(expressions=sorted(required), step_size="20 MB", library="ak"):
                    rows = []
                    for event in ak.to_list(chunk):
                        rows.append(photon_population(event, sample, cfg["weights"]))
                        result["events"] += 1
                        result["zero_candidate_events"] += int(len(event["pt"]) == 0)
                    if not rows:
                        continue
                    passed = np.concatenate([row[1] for row in rows])
                    weights = np.concatenate([row[2] for row in rows])
                    for key, value in counts(passed, weights).items():
                        result["overall"][key] += value
                    for variable, bins in edges.items():
                        values = np.concatenate([row[0][variable] for row in rows])
                        update = binned_counts(values, passed, weights, bins)
                        histogram = result["histograms"][variable]
                        histogram["underflow"] += update["underflow"]
                        histogram["overflow"] += update["overflow"]
                        for target, addition in zip(histogram["bins"], update["bins"]):
                            for key, value in addition.items():
                                target[key] += value
            path.unlink()
    for name, result in samples.items():
        if result["overall"]["sumw"] <= 0:
            raise ValueError(f"No positive-weight fiducial truth photons for {name}")
        result["overall"].update(efficiency_interval(result["overall"]))
        for histogram in result["histograms"].values():
            for statistics in histogram["bins"]:
                statistics.update(efficiency_interval(statistics))

    os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "egm-matplotlib"))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with output_workspace(output) as out:
        for variable, spec in variables.items():
            fig, ax = plt.subplots(figsize=(7, 5))
            bins = edges[variable]
            for name, result in samples.items():
                style = cfg.get("samples", {}).get(name, {})
                points = [(i, s) for i, s in enumerate(result["histograms"][variable]["bins"])
                          if s["efficiency"] is not None]
                if not points:
                    continue
                ax.errorbar([(bins[i] + bins[i + 1]) / 2 for i, _ in points],
                            [s["efficiency"] for _, s in points],
                            xerr=[(bins[i + 1] - bins[i]) / 2 for i, _ in points],
                            yerr=[[s["efficiency"] - s["low"] for _, s in points],
                                  [s["high"] - s["efficiency"] for _, s in points]],
                            fmt="o", markersize=4, capsize=2, label=style.get("label", name), color=style.get("color"))
            ax.set(xlabel=spec.get("label", variable), ylabel="HLT EGM candidate reconstruction efficiency",
                   xlim=(bins[0], bins[-1]), ylim=(0, 1.05))
            if ax.get_legend_handles_labels()[0]:
                ax.legend(fontsize=9)
            selection = contract["ntuplizer"]["selection"]
            ax.set_title(f"Reco pT > {selection['pt_min']:g} GeV, |etaSC| < {selection['abs_eta_max']:g}",
                         loc="right", fontsize=9)
            ax.text(0, 1.01, "CMS Simulation", transform=ax.transAxes, fontsize=12)
            fig.text(0.5, 0.01, f"Fiducial truth photons; no ID or trigger decision cut. Weights: {cfg['weights']}.",
                     ha="center", fontsize=8)
            if contract["synthetic"]:
                fig.suptitle("SYNTHETIC SOFTWARE TEST", color="darkred")
            fig.tight_layout(rect=(0, 0.035, 1, 0.96))
            for suffix in ["png", "pdf"]:
                fig.savefig(out / f"reco_efficiency_{variable}.{suffix}", dpi=160)
            plt.close(fig)
        write_json(out / "reconstruction_efficiency.json", dict(
            config=cfg, contract=contract, samples=samples, edges={v: b.tolist() for v, b in edges.items()},
            denominator="All stored fiducial photons in each sample's truth category, including unmatched photons",
            numerator="Denominator photons with a stored unique match to an accepted HLT EGM candidate, before ID",
            uncertainty="Approximate effective-N Wilson, z=1; no signed-weight cross-section inference",
            tails="Bins are half-open; underflow and overflow are recorded, not folded into edge bins"))
    print(f"Reconstruction efficiency plots: {output}")
