# Displaced EGM HLT

Rerun the Phase-2 HLT on PU200 samples and match HLT EGM candidates to gen photons.
If the ntuples are already on EOS, skip to [Plot distributions](#plot-distributions).

## Build on lxplus

Run once in a fresh Bash shell.

```bash
source /cvmfs/cms.cern.ch/cmsset_default.sh
export SCRAM_ARCH=el9_amd64_gcc13
mkdir -p "$HOME/EGM_HLT_Displaced"
cd "$HOME/EGM_HLT_Displaced"
cmsrel CMSSW_17_0_0
cd CMSSW_17_0_0/src
cmsenv
git clone https://github.com/tihsu99/Displaced_EGM_HLT.git
scram b -j 8
```

After editing the C++ code or headers, run `scram b -j 8` again before creating a new farm.

## Produce ntuples

Open a **second Bash shell** on lxplus without `cmsenv`.

```bash
source /cvmfs/cms.cern.ch/cmsset_default.sh
export EGM_CMSSW_BASE="$HOME/EGM_HLT_Displaced/CMSSW_17_0_0"
cd "$EGM_CMSSW_BASE/src/Displaced_EGM_HLT"
source env.sh

voms-proxy-init --voms cms --valid 192:00
export X509_USER_PROXY="$(voms-proxy-info --path)"
export EGM_EOS="root://eosuser.cern.ch//eos/user/${USER:0:1}/$USER/database/displaced_photon_HLT"
```

Select samples with `samples.<name>.enabled` in [production.yaml](config/production.yaml).
Give each production a new `campaign` name and use it for the farm and EOS paths below.

### Create the jobs and test 10 events per sample

```bash
export EGM_FARM="$PWD/farms/phase2_barrel_endcap_1700_v1"
(
    set -e
    python3 -m egm condor config/production.yaml --farm "$EGM_FARM" --dry-run
    for job in "$EGM_FARM"/jobs/*_00000.sh; do
        bash "$job" --local --n 10
    done
)
```

Each test prints the barrel and endcap counts and the directory containing `ntuple.root`.
If a region has no candidates, rerun that sample's script with a larger `--n`.

### Submit to Condor

Once every sample prints `LOCAL TEST PASSED`, submit the same farm.

```bash
python3 -m egm condor --farm "$EGM_FARM"
condor_q "$USER"
```

The 10-event limit applies only to local tests. Condor processes all events
in its temporary directory and writes `$EGM_EOS/<campaign>/<sample>/<job>.root`
and a `.root.json` receipt. Keep the CMSSW area unchanged until the jobs finish.

## Plot distributions

In a fresh lxplus shell, point `EGM_NTUPLES` to the completed campaign on EOS.
Use a new output directory each time.

```bash
cd "$HOME/EGM_HLT_Displaced/CMSSW_17_0_0/src/Displaced_EGM_HLT"
source env.sh
export EGM_NTUPLES="/eos/user/${USER:0:1}/$USER/database/displaced_photon_HLT/phase2_barrel_endcap_1700_v1"

python3 -m egm plot-variables \
    --inputs "$EGM_NTUPLES"/*/*.root \
    --config config/plots.yaml \
    --output "$EGM_NTUPLES/plots_v1"
```

The plots compare gen-matched signal candidates with all selected QCD candidates.
Each curve has unit area. The default selection requires pT > 5 GeV.

| Output | Supercluster acceptance | Example variables |
| --- | --- | --- |
| `plots_v1/barrel/` | `abs(etaSC) < 1.44` | `s_major`, `s_minor`, `r9` |
| `plots_v1/endcap/` | `1.6 <= abs(etaSC) < 3.0` | `hgcal_sigma2uu`, `hgcal_rvar`, `hgcal_iso` |

Both regions get `_linear` and `_log` plots in PNG and PDF.
Edit [plots.yaml](config/plots.yaml) to change variables or binning.

## Photon reconstruction efficiency

Use the signal ntuples in the same shell. The denominator includes all fiducial
signal photons, even in events with no candidates. The numerator counts those
matched to an HLT EGM candidate before ID.

```bash
python3 -m egm plot-reco-efficiency \
    --inputs "$EGM_NTUPLES"/gmsb/*.root "$EGM_NTUPLES"/hgg/*.root \
    --config config/reconstruction.yaml \
    --output "$EGM_NTUPLES/reconstruction_efficiency_cms"
```

Open `barrel/` or `endcap/` under `reconstruction_efficiency_cms/` for the linear and log plots.
Zero efficiencies appear only in the linear plots and `reconstruction_efficiency.json`.

### Scan projection depth and matching ΔR

Use the existing barrel/endcap signal ntuples. Both scans run in one pass.

```bash
python3 -m egm plot-reco-efficiency --scan \
    --inputs "$EGM_NTUPLES"/gmsb/*.root \
    --config config/reconstruction.yaml \
    --output "$EGM_NTUPLES/reco_scan_v1"
```

Check for zero nominal mismatches in both regions. Open `gmsb_depth_scan_linear.png`
and `gmsb_dr_scan_linear.png` under `reco_scan_v1/barrel/` and `reco_scan_v1/endcap/`.
The black points show the nominal settings. Edit `scan` in [reconstruction.yaml](config/reconstruction.yaml)
to change the [scan points](docs/physics.md#matching-scans).

[Photon matching and acceptance](docs/physics.md#photon-truth-matching) · [CMSSW and HLT variables](docs/cmssw.md)
