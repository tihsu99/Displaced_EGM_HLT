# Physics definitions and limits

## Study scope and source

The *Phase2 HLT: Displaced photon* slides (26 pages, PDF creation metadata
2025-04-22) study Phase2Spring24 PU200 samples. Pages 3-4 name GMSB and H -> gamma
gamma as signal and inclusive, EM-enriched and bcToE QCD as background. Both prompt
and displaced photons count as signal at trigger level. Page 6 sets the initial
acceptance to |etaSC| < 1.44 and pT > 5 GeV.

Page 3 proposes removing the photon-track DeltaR veto and PFHT requirement from
a Phase-1-inspired path. Its annotation explicitly mentions allowing prompt and
slightly displaced electrons. This is not proof that a particular Phase-2 menu
already implements those changes. The path also has a 60 GeV threshold; the
5 GeV object-study denominator is not the complete trigger denominator.

Pages 7-16 show pT, shower shape, Smajor, Sminor,
(Smajor-Sminor)/(Smajor+Sminor), H/E, ECAL isolation, HCAL isolation, R9 and track
isolation. The YAML exposes their source maps and bounds; the numerical feature
definitions are specified in the [CMSSW feature table](cmssw.md#feature-definitions).
The default `sigma_ieta_ieta` uses the `sigmaIEtaIEta5x5` instance, while R9 uses
the standard empty instance. H/E includes an explicit division of the HLT H map
by candidate energy. The replay lowers the supercluster ET threshold from 10 to
0 GeV before the analysis selection. Check distributions on actual samples;
these choices are not proof of equivalence to the original slide observables.

The default BDT omits pT as an input to reduce kinematic sculpting; pT remains in
the plots. Add `pt` to the feature YAML if an exact ten-input comparison is wanted.
The classifier implemented here is a BDT. The slides use a 64/32/16 DNN
architecture, so their classifier results are not directly reproduced.

Page 5 quotes background efficiency 0.0029. Visual inspection of page 20 shows
the cut point labeled (0.0029, 0.1091) and a DNN comparison point labeled
(0.0009, 0.1091); the latter is not a second cut measurement. Neither value is
embedded as a reproduced reference measurement. The exact isolation formulas and complete original cut configuration
are also absent. Current cut points are freshly tuned IDs, not a claimed
reproduction of that trigger path. A lower validation loss (page 23) alone does
not establish that overtraining is absent.

## LLP electrons need different treatment

1. Do not require `isPrompt` to identify LLP daughters. CMS's generator flag is
   an origin category, not a displacement threshold. An LLP daughter can have
   prompt-like status flags. Here an ancestor with a configured LLP PDG ID takes
   precedence over the prompt flag. All final-state e/g particles and their
   vertices are saved before downstream selection.
2. Do not inherit prompt dxy/dz limits, missing-inner-hit requirements, pixel-seed
   assumptions, conversion vetoes, track matching, or PV-based isolation without
   measuring their efficiency versus displacement. The ntuplizer applies none.
3. A calorimeter candidate can recover an electron when a standard GSF track or
   electron ID is inefficient. This first implementation reads calorimeter HLT
   EGM candidates; it is not a GSF-electron reconstruction implementation.
4. A charged electron bends in the magnetic field and radiates. The photon
   straight-line ECAL projection must not be used for it. Set
   `ntuplizer.matching.pdg_id: 11` and `ntuplizer.matching.direction: momentum`
   in production YAML only for an explicitly preliminary
   matching study; investigate charge/helix propagation, material, track matching
   and DeltaR closure before reporting displaced-electron efficiency.
5. Supply electron signal samples and their LLP ancestor IDs. The slide's HGG
   and neutralino-to-photon samples are not automatically electron signal samples.

The need to validate electron reconstruction independently is consistent with
the CMS discussion of low-pT displaced electrons and the different efficiencies
of low-pT and standard GED reconstruction:
[CMS EXO-24-036 overview](https://cms.cern/news/chasing-dark-matter-mysterious-electron-pairs/).

## Photon truth matching

The default final-state photon matching projects a ray from the generated
production vertex to the first forward intersection with a configured barrel
cylinder or either HGCal endcap disk, then compares
the direction from the detector origin to that point with the reconstructed
SuperCluster eta/phi. This addresses the geometric bias of comparing a displaced
photon's original momentum direction directly with an origin-pointing cluster.

This is a nominal-surface geometric approximation, not material propagation or a
full detector simulation. The configured barrel is R=129 cm, |z|<300 cm; the
HGCal disks are at z=+/-321.05 cm with 31.4<=R<152.33 cm. All dimensions are YAML
parameters. The HGCal values follow the D110/v17 front envelope (see `cmssw.md`),
not the shower barycenter depth. This prescription must be checked with matching
DeltaR distributions versus displacement on actual samples.

The fiducial decay volume is R_vertex<129 cm and |z_vertex|<321.05 cm. Photons
produced beyond that volume, rays missing both active surfaces, and rays in the
eta transition region are outside the denominator. This explicitly excludes
decays inside/downstream of the calorimeters. The surface reached first is
chosen before applying the projected eta acceptance; a rejected barrel ray is
not reassigned to the endcap. Both positive and negative endcaps are included.
`region` and `gen_region` prevent matching across detector regions.
Electrons cannot select this mode. Matching is deterministic greedy nearest-dR
with one reconstructed candidate per generated particle; validate ambiguity and
DeltaR dependence in dense topologies. There is no relative-pT matching cut.

## What is measured

| Quantity | Numerator | Denominator |
| --- | --- | --- |
| Signal ID efficiency | Truth-matched reconstructed signal objects passing ID | Truth-matched reconstructed signal objects in the reco acceptance and gen fiducial volume |
| Signal reconstruction efficiency | Fiducial truth photons with a stored unique match to an accepted HLT EGM candidate, before ID | All truth-selected fiducial generated photons, including unmatched photons and zero-candidate events |
| Background object efficiency | QCD candidates passing ID | QCD reconstructed candidates in the reco acceptance |
| Signal reconstruction-times-ID efficiency | Fiducial generated signal particles uniquely matched to a candidate passing ID | All truth-selected fiducial generated signal particles, including unmatched ones |
| Event acceptance | Events with at least one selected candidate passing ID | All processed events, including zero-candidate events |

`plot-reco-efficiency` computes the reconstruction row directly from ROOT using
the stored matching indices and generator fiducial flags. It counts truth
particles, not reconstructed objects or only the subset with a match. The default
fiducial flag requires gen pT > 5 GeV and a valid straight photon ray reaching
the barrel with projected |eta| < 1.44 or the endcap with 1.6<=|eta|<3.0.
Reco candidates have their own pT > 5 GeV and corresponding |etaSC| selection.
The two denominators are grouped using `gen_region`, including unmatched photons.
Thus the numerator includes the effect
of that reco acceptance, but no ID or HLT path decision.

All status-1 electrons and photons are stored from the configured `genParticles`
collection even when there are no accepted reco objects. In the default photon
profile only PDG ID 22 participates in matching and fiducial selection. Stored
electrons have no electron matching decision: their zero fiducial flags and
absence from `matched_gen_index` cannot be interpreted as electron inefficiency.
This ntuple does not implement a pixel-seed/GSF electron reconstruction study.

Signal truth categories are kept separately by sample. Prompt means `isPrompt`
with no configured LLP ancestor. LLP means a configured ancestor, without an
additional displacement cut. Non-signal matched objects in a signal sample are
excluded rather than relabeled as signal. QCD candidates follow the slide's
sample-origin background definition, including any real photons in QCD.

The efficiency plots label the photon production vertex coordinates as
$d_{xy} = \sqrt{v_x^2 + v_y^2}$ (`gen_lxy`) and $|d_z| = |v_z|$ (`gen_abs_z`).
Both are measured in cm from the detector origin. These labels do not denote
track impact parameters or the LLP proper lifetime. Generator acceptance plots
use gen kinematics and reconstructed-ID plots use reco kinematics. Bin overflows are not
folded into the edge bins for efficiency plots. The direct `plot-variables`
shape comparisons include underflow/overflow in the edge bins and record their
counts in `distributions.json`.

## Matching scans

Both scans keep the original `gen_fiducial`, `gen_region`, truth category and weights.
Matching uses all stored superclusters and all valid photon projections in the same
region, including photons outside the efficiency denominator. Pairs are assigned
greedily in increasing ΔR, once per photon and candidate.

- `depth_cm` adds a distance in cm to the barrel radius or the endcap disk's
  absolute z coordinate. The matching cone stays at the ntuple's `max_dr`.
- `max_dr` varies the matching cone using the stored front-face coordinates.

The zero-depth point and nominal cone are always included. The JSON stores
the original decisions in `histograms.gen_lxy` and the rematched counts in
`scan.depth_cm` and `scan.max_dr` for each region and sample. `nominal_mismatches`
counts changes in the fiducial photons' pass/fail decisions at the nominal point.
Small differences can arise from the precision of the stored coordinates.

Markers are staggered within each bin for readability. Horizontal bars show the
full bin. A wider cone can accept unrelated candidates in pileup. These scans
cannot recover candidates removed by the original reco selection.

## Weights and physical rates

Signed generator weights are preserved. ID training and shape/efficiency plots
use the configured absolute or unit weights. Optional equal sample balance is
learned only on the training split and reused for validation/test. Precision,
accuracy and mixture ROC depend on that choice. These are not signed-weight
cross-section estimates. Per-sample plots expose unequal prompt/displaced and
background performance; combined working points do not guarantee every sample
reaches the target.

Inclusive QCD, EM-enriched QCD and bcToE QCD overlap. They must not simply be added
as independent physical backgrounds. A rate in Hz requires a validated disjoint
sampling/stitching prescription, generator bias/filter weights, cross sections
and sum of generator weights, target luminosity or a validated rate sample, L1
seeds, trigger thresholds, full path logic and prescales. No Hz result is produced.
Reported intervals use positive-weight effective-N Wilson approximations, not
exact weighted confidence coverage or negative-weight statistical inference.
