"""Executed inside the selected CMSSW runtime (no analysis dependencies)."""
import json
import os
from pathlib import Path
import subprocess
import sys

from inspection import run_inspection

print("[stage] Loading ROOT", flush=True)
import ROOT

job = json.loads(Path("resolved.json").read_text())
if os.environ.get("CMSSW_VERSION") != job["cmssw"]["release"]:
    raise RuntimeError("Active CMSSW release does not match the frozen job")
if job["cmssw"]["runtime"] == "prebuilt" and Path(os.environ.get("CMSSW_BASE", "")).resolve() != Path(job["cmssw"]["base"]).resolve():
    raise RuntimeError("Active CMSSW_BASE differs from the configured prebuilt area")
files = job["input_files"]
print(f"[stage] Inspecting input: {files[0]}", flush=True)
# Diagnose opening the input before edmProvDump suppresses ROOT open errors.
for command, output in [([sys.executable, "-u", "scripts/inspection.py", files[0]], "event_content.txt"),
                        (["edmProvDump", files[0]], "input_provenance.txt")]:
    run_inspection(command, output,
                   job["production"]["inspection_timeout_seconds"],
                   job["production"]["inspection_heartbeat_seconds"])
if job["cmssw"]["mode"] == "rerun":
    pset = job["cmssw"]["replay_pset"]
else:
    pset = "Ntuplizer/test/ntuple_cfg.py"
args = [pset, "job=resolved.json", "inputFiles=" + ",".join(files),
        "outputFile=ntuple.root", f"maxEvents={job['max_events']}"]
if job["cmssw"]["mode"] == "existing":
    print("[stage] Dumping the ntuple configuration", flush=True)
    with open("ntuple_config.py", "w") as output:
        subprocess.run(["edmConfigDump", *args], stdout=output, check=True)
print(f"[stage] cmsRun: mode={job['cmssw']['mode']}, maxEvents={job['max_events']}", flush=True)
subprocess.run(["cmsRun", "-j", "FrameworkJobReport.xml", *args], check=True)
print("[stage] cmsRun completed; checking ntuple.root", flush=True)
source = ROOT.TFile.Open("ntuple.root")
if not source or source.IsZombie() or source.TestBit(ROOT.TFile.kRecovered):
    raise RuntimeError("Output ROOT file is invalid or recovered")
tree = source.Get("egm/Events")
if not tree or tree.GetEntries() == 0:
    raise RuntimeError("No processed events")
required = {"run", "lumi", "event", "gen_weight", "pt", "eta", "phi", "sc_eta", "sc_phi",
            "gen_pt", "gen_eta", "gen_phi", "gen_vx", "gen_vy", "gen_vz", "gen_pdg_id", "gen_prompt", "gen_llp", "gen_fiducial"} | set(job["ntuplizer"]["maps"])
required |= {"matched_gen_index", "match_dr", "match_pdg_id", "match_prompt", "match_llp", "match_gen_fiducial"}
missing = required - {branch.GetName() for branch in tree.GetListOfBranches()}
if missing:
    raise RuntimeError(f"Missing branches: {sorted(missing)}")
import math
summary = dict(events=0, candidates=0, gen_particles=0, sum_gen_weight=0.0, sum_abs_gen_weight=0.0)
summary["features"] = {name: dict(entries=0, min=None, max=None) for name in job["ntuplizer"]["maps"]}
summary["matched_candidates"] = 0
if not source.Get("egm/metadata"):
    raise RuntimeError("Missing ntuple provenance")
for entry in tree:
    weight = float(entry.gen_weight)
    if not math.isfinite(weight):
        raise RuntimeError("Nonfinite generator weight")
    summary["events"] += 1
    summary["candidates"] += len(entry.pt)
    summary["gen_particles"] += len(entry.gen_pt)
    summary["sum_gen_weight"] += weight
    summary["sum_abs_gen_weight"] += abs(weight)
    summary["matched_candidates"] += sum(index >= 0 for index in entry.matched_gen_index)
    for name, statistics in summary["features"].items():
        values = list(getattr(entry, name))
        if len(values) != len(entry.pt) or not all(math.isfinite(v) for v in values):
            raise RuntimeError(f"Invalid feature array: {name}")
        if values:
            statistics["entries"] += len(values)
            statistics["min"] = min(values) if statistics["min"] is None else min(statistics["min"], min(values))
            statistics["max"] = max(values) if statistics["max"] is None else max(statistics["max"], max(values))
if job["local_test"] and summary["candidates"] == 0:
    raise RuntimeError("No candidates; increase the smoke event count or inspect the HLT products")
source.Close()
Path("inspection.json").write_text(json.dumps(summary, indent=2))
print(f"[stage] Ntuple validated: {summary['events']} events, {summary['candidates']} candidates", flush=True)
