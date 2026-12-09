# Displaced EGM HLT

Produce ROOT ntuples of HLT EGM variables and generator matches, then plot
signal versus background distributions directly from those ntuples.

```text
sample -> L1/HLT reconstruction -> EgammaObject -> gen matching -> ntuple on EOS
ntuple -> plot-variables -> signal/background distributions
```

Use **CMSSW_17_0_0, el9_amd64_gcc13** for the configured Phase2Spring24 inputs.
CMSSW 20_X breaks compatibility with legacy non-RAW data formats; the 20_1_0_pre5
attempt failed while opening the GMSB file. The 17_0_0 dictionaries and HLT
configuration have been source-checked; full sample processing remains unvalidated.
See [CMSSW implementation](docs/cmssw.md) for the compatibility evidence.
Run the following commands in Bash on lxplus EL9.

## 1. Create the CMSSW area and build the ntuplizer

In a fresh shell:

```bash
source /cvmfs/cms.cern.ch/cmsset_default.sh
export SCRAM_ARCH=el9_amd64_gcc13
export EGM_WORKDIR=/absolute/path/to/workdir
mkdir -p "$EGM_WORKDIR"
cd "$EGM_WORKDIR"
cmsrel CMSSW_17_0_0
cd CMSSW_17_0_0/src
cmsenv
git clone https://github.com/tihsu99/Displaced_EGM_HLT.git
scram b -j 8
edmPluginHelp -p EGMNtuplizer
```

Set `EGM_WORKDIR` to your working directory. The clone itself provides the CMSSW
package at `src/Displaced_EGM_HLT/Ntuplizer`; `scram b` builds it in place.
The last command must find `EGMNtuplizer` and list its parameter descriptions.
Parameter values come from the production YAML through the bundled cmsRun
configuration; the generated cfi alone is not a complete job configuration.
Keep the compiled area accessible at the same path from Condor workers.
After editing `Ntuplizer/plugins/EGMNtuplizer.cc`,
run `scram b -j 8` in that CMSSW area and prepare a new farm.

Source layout:

```text
Ntuplizer/plugins/    C++ ntuplizer
Ntuplizer/interface/ Generator matching
Ntuplizer/python/    Shared reconstruction and ntuple configuration
Ntuplizer/test/      cmsRun entry points
scripts/             Condor worker and runtime activation
config/              Sample, production and plotting YAML
```

## 2. Activate analysis tools and set the output location

Open a **second fresh shell**, without `cmsenv`:

```bash
source /cvmfs/cms.cern.ch/cmsset_default.sh
export EGM_WORKDIR=/absolute/path/to/workdir
export EGM_CMSSW_BASE="$EGM_WORKDIR/CMSSW_17_0_0"
cd "$EGM_CMSSW_BASE/src/Displaced_EGM_HLT"
source env.sh
voms-proxy-init --voms cms --valid 192:00
export X509_USER_PROXY=$(voms-proxy-info --path)
export EGM_EOS="root://eosuser.cern.ch//eos/user/${USER:0:1}/$USER/database/displaced_photon_HLT"
python3 -m egm validate config/production.yaml
```

Expect `Configuration valid:` followed by the enabled sample names. The configuration
contains the release, conditions, replay sequence, InputTags and five dataset
names. Change `samples.<name>.enabled` to choose samples; change `campaign` for
each new production. `EGM_EOS` and `EGM_CMSSW_BASE` are the two site-specific paths.

`env.sh` sources `LCG_107/x86_64-el9-gcc14-opt` and checks the analysis libraries.
Its setup path is controlled by `config/environment.sh` or `EGM_LCG_SETUP`.
If that check fails, stop and select a compatible centrally installed view.

## 3. Produce ntuples with Condor

Edit `config/production.yaml`: select the enabled samples and set `storage.eos`
through `EGM_EOS`. The photon defaults are pT > 5 GeV, barrel |etaSC| < 1.44,
and endcap 1.6 <= |etaSC| < 3.0. `ntuplizer.selection.regions` controls these ranges.
`ntuplizer.matching` controls the generator PDG ID, matching cone and displaced
photon propagation to the barrel cylinder and both HGCal endcap disks. Electron matching requires its own
validated prescription.

For an existing checkout, rebuild with `cmsenv; scram b -j 8` in the CMSSW shell
after updating the sources, then use the separate analysis shell below. This
campaign writes schema-3 ntuples with region-aware features and matching. The old
barrel-only ntuples cannot supply endcap objects; create a new farm and output
campaign instead of reusing their frozen jobs.

From the repository root, create all jobs under `./farms/`. Omitting `--max-files`
and `--samples` includes every file of every enabled sample:

```bash
export EGM_FARM="$PWD/farms/phase2_barrel_endcap_1700_v1"
(
    set -e
    python3 -m egm condor config/production.yaml --farm "$EGM_FARM" --dry-run
    # Test at most 10 events from the first file of each enabled sample.
    for job in "$EGM_FARM"/jobs/*_00000.sh; do
        bash "$job" --local --n 10
    done
)
```

`condor --dry-run` creates `jobs/<sample>_<index>.sh`, job configuration and
`jobs.sub`; it does not execute or submit jobs. `bash job.sh --local --n 10`
processes at most 10 events from the first input file without uploading data.
Without `--n`, local jobs use `production.local_test_events` (100 by default).
The same override is available as `python3 -m egm local-test --farm "$EGM_FARM" --n 10`.
The worker prints the effective event limit and records it in the test receipt.
It also reports candidate, matched-candidate and fiducial-photon counts per region.
Inspect those counts and the active-feature extrema in `inspection.json`; a
10-event test with no endcap candidates has not exercised the endcap feature values.
Increase `--n` for that sample before treating endcap processing as validated.
`--n` must be positive and requires local mode; startup and file-opening time are
not bounded by the event count. Condor executes the same shell without `--local`
for production. Submission checks the frozen source, scripts, configuration and
compiled library, and requires a matching successful test for every sample.
The default full-production campaign is `phase2_barrel_endcap_1700_v1` with
`production.max_events: -1`. For an optional one-file batch pilot, use
`--max-files 1` with a separate campaign/farm. Never overwrite an existing campaign.

The subshell stops on any failed preparation or local test. The event limit
applies only to these local checks; submitted jobs use the frozen YAML's
`max_events: -1`. Successful tests from a different farm do not satisfy this
farm's source/configuration checks. After all samples print `LOCAL TEST PASSED`,
the following command **submits** the complete farm:

```bash
python3 -m egm condor --farm "$EGM_FARM"
condor_q "$USER"
```

Use the same name for the YAML campaign and farm directory to keep runs easy to
identify. The EOS layout is `<EGM_EOS>/<campaign>/<sample>/<job>.root`, with a
`.root.json` completion receipt for each job. Changing `EGM_EOS` after preparation
does not change the frozen output paths. Keep the prebuilt CMSSW package unchanged
until these jobs finish. Check held jobs with `condor_q -hold`; a local test has
not tested the production EOS upload.

Local tests stream CMSSW output to the terminal and retain the same output in
the printed `LOG` path (`<scratch>/worker.log`). Preparation prints the `SOURCE`
checkout; each job prints its `WORKER` path, `MODE`, job ID and sample name.
Stage messages identify CMS setup, input inspection, `cmsRun` and ntuple validation.
Input inspection prints the first input URL and elapsed time every
`production.inspection_heartbeat_seconds` (30 by default). Each provenance or
branch inspection command stops the job after `production.inspection_timeout_seconds`
(300 by default); its partial output stays in scratch. These are pre-HLT checks,
so `--n` does not bound their duration. Branch inspection uses `scripts/inspection.py`
to retain ROOT/XRootD errors, and records full branch names and classes in
`event_content.txt` without reading event entries. For a job already
running, use `tail -f <scratch>/worker.log` on the same lxplus host. Condor jobs
keep the full log in scratch and print its last 100 lines on processing failure.
Each farm contains frozen copies of the worker and source bundle. After updating
the checkout, choose a new `EGM_FARM` and repeat `--dry-run`; updating the checkout
alone does not update an existing farm. If preparation fails, stop before the
local-test loop so that it does not run an older farm.

Each worker activates the prebuilt CMSSW area and reads its `root://` inputs
directly. Reconstruction, matching and ntuple writing run in one `cmsRun`;
the ntuple, generated configurations and logs stay in `_CONDOR_SCRATCH_DIR`.
Set `production.stage_inputs: true` only to copy each complete input file to
scratch before processing. The default is `false`, including for local tests.
Only the final ntuple and small job provenance/receipt files are uploaded to
`storage.eos/<campaign>/<sample>/`. Successful workers remove their scratch area.
AFS holds code and small submission files. Failed/local jobs retain diagnostics.
The outer worker uses system XRootD tools for optional input copies and EOS
uploads; `cmsRun` uses the selected CMSSW runtime. Changes to the YAML or worker
scripts require preparing a new farm with `--dry-run`.

The ROOT tree `egm/Events` stores kinematics, `s_major`, `s_minor`, shower shapes,
isolations, generator particles and per-candidate matching fields:
`matched_gen_index`, `match_dr`, `match_pdg_id`, `match_prompt`, `match_llp`,
`match_gen_fiducial`. Unmatched objects have index and distance -1.
Schema 3 adds `region`, `gen_region`, `gen_calo_eta/phi`, `gen_calo_valid`, and
`<variable>_valid` masks. Region IDs are 1 (barrel), 2 (endcap), or 0 for a truth
particle with no accepted projection. A variable outside its applicable detector
region is stored as NaN with mask 0, never as a physical zero. Active values must
be finite; zeros returned by the official producer remain zeros.
`egm/metadata` records the sample, variable sources, matching settings and CMSSW
configuration. Missing required EGM variables fail the job rather than becoming
zero. Events with zero accepted objects are retained. Production jobs with no
accepted objects also retain their ntuple and receipt so their truth denominator
is not lost. Local tests still require candidates to exercise the variable checks.

The `gen_*` arrays retain every status-1 photon/electron from the configured
generator collection, irrespective of reconstruction or matching. The default
matching is photon-only: electrons are stored, but are not matched and have
`gen_fiducial = 0` under this photon definition. This is not evidence of failed
electron reconstruction. Pixel-seed/GSF electron efficiency needs its own
reconstruction and matching definition.

## 4. Plot signal versus background

Once the jobs finish and their completion receipts are present, point the plot
command at the final ROOT ntuples on mounted EOS:

```bash
export EGM_NTUPLES="/eos/user/${USER:0:1}/$USER/database/displaced_photon_HLT/phase2_barrel_endcap_1700_v1"
python3 -m egm plot-variables --inputs "$EGM_NTUPLES"/*/*.root --config config/plots.yaml --output "$EGM_NTUPLES/plots"
```

Use the mounted path corresponding to your configured `storage.eos`; explicit
`root://` input URLs also work. Input files are buffered in local temporary
storage one at a time. The output directory must be new.

`config/plots.yaml` controls variable names, binning, labels, colors and
`y_scales: [linear, log]`. A single run writes both scales as PNG/PDF overlays:
for example, `s_major_linear.png`, `s_major_linear.pdf`, `s_major_log.png` and
`s_major_log.pdf`. Both versions use the same bin contents and normalization.
`distributions.json` records bin contents, counts and provenance once.
The default plot configuration writes separate `barrel/` and `endcap/` folders.
`regions` selects each region's variables; acceptance and feature applicability
come from the frozen ntuple metadata. Barrel uses ECAL shapes and isolation;
endcap uses HGCal shower covariances (`sigma2uu/vv/ww/xx/yy/zz`), R-variable, H/E and
layer-cluster isolation. Kinematics and track isolation are plotted in both.
It reads the stored matching results; no training or intermediate analysis table
is required.

GMSB signal uses LLP-matched photons; H to gamma gamma uses prompt-matched photons.
Both require the stored generator fiducial flag. Background uses all selected
HLT candidates. Each sample is normalized separately with absolute generator
weights; overlapping QCD samples are not added together. Underflow/overflow are
included in the edge bins. These are shape comparisons, not cross sections or
trigger rates. Plot inputs with incompatible definitions or duplicate jobs are
rejected.

For `shape_asymmetry`, `undefined: skip` excludes candidates with
`s_major + s_minor <= 0` from that variable only. Their stored `s_major`, `s_minor`
and other variables remain in their own plots. Warnings and `distributions.json`
report excluded counts, weights and the first offending values/file per sample.
Each variable is normalized using its own defined entries; an empty sample curve
is labelled rather than drawn as zeros. Set `undefined: error` to stop instead.
Nonfinite values of region-applicable variables still fail validation.

## 5. Plot photon reconstruction efficiency

Use completed signal ntuples directly; no ID model, training or Parquet conversion
is required. Set `EGM_NTUPLES` to the completed campaign directory on mounted EOS:

```bash
python3 -m egm plot-reco-efficiency \
    --inputs "$EGM_NTUPLES"/gmsb/*.root "$EGM_NTUPLES"/hgg/*.root \
    --config config/reconstruction.yaml \
    --output "$EGM_NTUPLES/reconstruction_efficiency"
```

The denominator is all stored fiducial photons in the sample's truth category:
LLP descendants for GMSB, prompt photons without LLP ancestry for H to gamma gamma.
The numerator is those photons referenced by a stored `matched_gen_index`, before
any ID or trigger decision cut. Unmatched truth photons and zero-candidate events
remain in the denominator. Reconstruction includes the stored reco acceptance
(pT > 5 GeV and the corresponding barrel/endcap eta range); it is not an efficiency below that
threshold or a full HLT-path efficiency.

`config/reconstruction.yaml` controls labels, bin edges and absolute/unit weights.
The definition of fiducial acceptance and matching comes from the ntuple metadata.
The command writes separate `barrel/` and `endcap/` PNG/PDF curves, each with
`_linear` and `_log` versions, versus generated pT, momentum eta, production
radius and |z|, plus `reconstruction_efficiency.json` with numerator/denominator
counts, weighted sums, intervals and input provenance. Empty bins have null
efficiency and are omitted from the curves; tails are counted but not folded.
Zero efficiency remains zero in the JSON and linear plot; it cannot be shown at
zero on a logarithmic y axis. The region is determined by the projected truth
position, not by the original photon momentum eta.
The intervals use an approximate effective-N Wilson construction with z=1.
Absolute generator weights are not a signed-weight cross-section estimate.

This measures photon HLT calorimeter-candidate reconstruction. The optional
`evaluate` command instead reports ID efficiency and reconstruction-times-ID
efficiency after training; these are different quantities.
The optional `config/study.yaml` ID-training profile remains barrel-only; it does
not define a combined ECAL/HGCal classifier.
