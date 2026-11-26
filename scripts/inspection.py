"""Bound metadata inspection and report progress while external tools are silent."""
import subprocess
import sys
import time


def run_inspection(command, output, timeout_seconds, heartbeat_seconds):
    name = command[0]
    print(f"[stage] {name} -> {output} (timeout {timeout_seconds}s)", flush=True)
    started = time.monotonic()
    with open(output, "w") as handle, subprocess.Popen(command, stdout=handle) as process:
        try:
            while True:
                remaining = timeout_seconds - (time.monotonic() - started)
                try:
                    status = process.wait(timeout=max(0, min(heartbeat_seconds, remaining)))
                    break
                except subprocess.TimeoutExpired:
                    elapsed = time.monotonic() - started
                    if elapsed >= timeout_seconds:
                        raise RuntimeError(
                            f"{name} timed out after {timeout_seconds}s; HLT has not started. "
                            f"Input: {command[-1]}; partial output: {output}. "
                            "Inspect input access or adjust production.inspection_timeout_seconds."
                        ) from None
                    print(f"[stage] {name} still running: {elapsed:.0f}s elapsed; output: {output}", flush=True)
        except BaseException:
            process.kill()
            process.wait()
            raise
    if status:
        raise subprocess.CalledProcessError(status, command)
    print(f"[stage] {name} completed in {time.monotonic() - started:.1f}s", flush=True)


def dump_event_content(filename):
    """List branch metadata without suppressing ROOT/XRootD diagnostics."""
    print("[stage] Loading ROOT for input branch inspection", file=sys.stderr, flush=True)
    import ROOT

    ROOT.gROOT.SetBatch()
    print(f"[stage] Opening input ROOT file: {filename}", file=sys.stderr, flush=True)
    source = ROOT.TFile.Open(filename)
    if not source:
        raise RuntimeError(f"Could not open input ROOT file: {filename}")
    try:
        if source.IsZombie():
            raise RuntimeError(f"Input ROOT file is invalid: {filename}")
        print("[stage] Input opened; listing Events branch metadata", file=sys.stderr, flush=True)
        tree = source.Get("Events")
        if not tree or not tree.InheritsFrom("TTree"):
            raise RuntimeError(f"Input has no Events TTree: {filename}")
        print("Class\tBranch", flush=True)
        for branch in tree.GetListOfBranches():
            print(f"{branch.GetClassName()}\t{branch.GetName()}", flush=True)
    finally:
        source.Close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Inspect EDM branch metadata with visible ROOT errors")
    parser.add_argument("input_file")
    dump_event_content(parser.parse_args().input_file)
