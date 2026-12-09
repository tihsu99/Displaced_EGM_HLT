# CMSSW profile and implementation

## Release choice for Phase2Spring24 inputs

The default is **CMSSW_17_0_0** with **el9_amd64_gcc13**, checked on 2026-11-18.
It is the latest published 17_X release in the
[release list](https://github.com/cms-sw/cmssw/releases), published on 2026-11-05.
The [build and upload record](https://github.com/cms-sw/cmssw/issues/52395#issuecomment-6658918265)
confirms availability for EL9 GCC13.

The [20_X schema transition](https://github.com/cms-sw/cmssw/pull/50968)
moved stored types into `io_v1`, reset their class versions and removed legacy
read rules for non-RAW types. The configured GEN-SIM-DIGI-RAW-MINIAOD files
contain such types. A 20_1_0_pre5 local test opened the remote GMSB file but
aborted in `PoolSource` initialization with `TStreamerInfo::BuildCheck` for
`l1t::SAMuon`: the stored and active layouts had version 3 but different checksums.
No event was processed. Existing input drop rules did not avoid this failure.

The [14_0_0 dictionary](https://github.com/cms-sw/cmssw/blob/CMSSW_14_0_0/DataFormats/L1TMuonPhase2/src/classes_def.xml)
records `l1t::SAMuon` version 3 with checksum `3294978731`.
The [17_0_0 dictionary](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/DataFormats/L1TMuonPhase2/src/classes_def.xml)
retains that version/checksum alongside current version 4; the
[20_1_0_pre5 dictionary](https://github.com/cms-sw/cmssw/blob/CMSSW_20_1_0_pre5/DataFormats/L1TMuonPhase2/src/classes_def.xml)
instead declares `l1t::io_v1::SAMuon` version 3 with checksum `2872078027`.
The input file's checksum was not printed in the failure log, so this source
comparison is not a measurement of its exact streamer metadata.

This evidence supports using the 17_X release for the next local test.
It does not establish successful processing of every required product, the HLT
replay, or the final ntuple. Do not bypass the failure by disabling ROOT errors
or changing a dictionary version locally.

## Input campaign and reconstruction settings

| Setting | Value |
| --- | --- |
| Input campaign | Phase2Spring24DIGIRECOMiniAOD, PU200 |
| Input data tier | GEN-SIM-DIGI-RAW-MINIAOD |
| Input conditions | `140X_mcRun4_realistic_v4` |
| Replay geometry | `ExtendedRun4D110` |
| Replay era | `Phase2C17I13M9` |
| Replay conditions | `auto:phase2_realistic_T35` |
| HLT menu / process | `75e33` / `HLTX` |
| Aging customization | `customise_aging_1000` |

The release's [recipe for 14X inputs](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/DPGAnalysis/Phase2L1TNanoAOD/README.md)
specifies D110, this era, T35 conditions and the aging customization for
Phase2Spring24. Its L1/NanoAOD steps are not part of this ID extraction path.
The [geometry registry](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Configuration/StandardSequences/python/GeometryConf.py)
retains D110; the [geometry description](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Configuration/Geometry/README.md)
identifies its tracker as T35.

The [autoCond base](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Configuration/AlCa/python/autoCond.py)
is `170X_mcRun4_realistic_v1`, with tracker-specific overrides from
[autoCondPhase2](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Configuration/AlCa/python/autoCondPhase2.py).
Use the complete `auto:phase2_realistic_T35` setting: the base tag alone omits
those overrides. The worker records the resolved tag and `toGet` entries.

These are campaign-based defaults. The worker saves `edmProvDump` and
`edmDumpEventContent` for the actual file. Confirm its geometry and available RAW,
tracker/HGCal digis and generator ancestry against those records. The dataset
name's 140X tag does not identify its exact producer patch release.

## Inclusive feature reconstruction

`Ntuplizer/test/replay_cfg.py` invokes `cmsDriver.py --no_exec --no_output` with the YAML's
conditions, geometry, era and steps (`L1,L1TrackTrigger,L1P2GT,HLT:75e33`). The
generated L1/HLT schedule is retained. An additional unconditional path from
`cmssw.replay.sequence` supplies every configured feature. It uses the release's
[unseeded photon producers](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/sequences/HLTPhoton108EBTightIDTightIsoUnseededSequence_cfi.py),
plus R9 and track isolation. This additional path rejects EDFilter modules;
ntupling is not conditional on any trigger decision. Zero-candidate events are
retained. Track isolation requires the
[HLT tracking sequence](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/sequences/HLTTrackingSequence_cfi.py).

The default [ECAL supercluster producer](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltParticleFlowSuperClusterECALUnseeded_cfi.py)
has `thresh_SCEt = 10.0`. The YAML overrides this to 0.0 before the 5 GeV analysis
selection in the ntuplizer. Other clustering thresholds remain those of the
release. This is an inclusive ID study, not a measurement of the original path's rate.

The [candidate producer configuration](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltEgammaCandidatesUnseeded_cfi.py)
combines ECAL barrel superclusters with `hltTiclEGammaSuperClusterProducerUnseeded`.
The YAML also lowers that HGCal producer's `superclusterEtThreshold` from 4 to 0
GeV, leaving the common 5 GeV candidate cut in the ntuplizer. Other TICL thresholds
remain unchanged. Analysis keeps the configured barrel and endcap eta ranges.
Old HLT products are dropped on input. After the paths run, an EndPath
executes `hltEgammaHLTExtra` followed by `EGMNtuplizer`. Both consume the current
`HLTX` products. `TFileService` writes the final ntuple directly; no intermediate
EDM file or offline RECO/PAT step is needed for these online variables.

This follows the L1/HLTX/Extra object chain in `EGamma-Workflow` and the Phase-2
timing study. The L1 steps and `customisePhase2TTOn110` are also present in the
release's linked 14X-input recipe. Neither reference establishes runtime
compatibility of this exact GMSB sample with the configured release.

## Feature definitions

All maps are keyed to `hltEgammaCandidatesUnseeded::HLTX`. The YAML specifies
module, instance and process explicitly. `hltEgammaHLTExtra:Unseeded:HLTX` copies
these entries to variables named `moduleLabel[_instance]`. The ntuplizer reads
these named variables with `hasVar` checks, including
`hltEgammaClusterShapeUnseeded_sMajor` and `hltEgammaClusterShapeUnseeded_sMinor`.

| Branch | Module / instance in `HLTX` | Stored quantity |
| --- | --- | --- |
| `sigma_ieta_ieta` | `hltEgammaClusterShapeUnseeded:sigmaIEtaIEta5x5` | Square root of noZS 5x5 local eta covariance |
| `s_major` | `hltEgammaClusterShapeUnseeded:sMajor` | Seed-cluster second-moment major component |
| `s_minor` | `hltEgammaClusterShapeUnseeded:sMinor` | Seed-cluster second-moment minor component |
| `hoe` | `hltEgammaHoverEUnseeded` | Map's hadronic energy divided by candidate energy |
| `ecal_iso` | `hltEgammaEcalPFClusterIsoUnseeded` | Release-defined ECAL PF-cluster isolation, without rho correction |
| `hcal_iso` | `hltEgammaHcalPFClusterIsoUnseeded` | HCAL PF-cluster ET isolation, without rho correction |
| `r9` | `hltEgammaR9Unseeded` (empty instance) | Standard e3x3 / raw supercluster energy |
| `track_iso` | `hltEgammaHollowTrackIsoUnseeded` | Scalar track-pT isolation from `hltGeneralTracks` |
| `hgcal_sigma2uu/vv/ww` | `hltEgammaHGCALIDVarsUnseeded:sigma2uu/vv/ww` | PCA covariance eigenvalues in cm^2, not their square roots |
| `hgcal_sigma2xx/yy/zz` | `hltEgammaHGCALIDVarsUnseeded:sigma2xx/yy/zz` | Cartesian shower covariances in cm^2 |
| `hgcal_rvar` | `hltEgammaHGCALIDVarsUnseeded:rVar` | Cylinder-contained hit energy / raw SC energy |
| `hgcal_hoe` | `hltEgammaHGCALIDVarsUnseeded:hForHOverE` | Hadronic layer-cluster energy / candidate energy |
| `hgcal_iso` | `hltEgammaHGCalLayerClusterIsoUnseeded` | Official layer-cluster isolation energy in GeV |

The [HGCal ID producer](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEgamma/EgammaHLTProducers/plugins/EgammaHLTHGCalIDVarProducer.cc)
uses `hltParticleFlowRecHitHGC` and `hltMergeLayerClusters`, with a 2.8 cm cylinder.
Its default H cone is DeltaR=0.15. The
[shower helper](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEgamma/EgammaTools/src/HGCalShowerShapeHelper.cc)
assigns sigma2ww to the largest PCA eigenvalue, sigma2uu to the middle one, and
sigma2vv to the smallest. PCA weights are hit energies (without SC fractions);
R-variable uses hit fractions and a cell-size allowance. The helper can return
zero widths when it lacks enough hits; the ntuple preserves that official result.
The [HLT isolation configuration](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltEgammaHGCalLayerClusterIsoUnseeded_cfi.py)
uses DeltaR=0.20, EM/hadronic vetoes 0.02/0.00, minimum energies 0.02/0.07 GeV,
`useEt=False`, and no rho correction. It is distinct from custom timing isolation.

The [cluster-shape implementation](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEgamma/EgammaHLTProducers/plugins/EgammaHLTClusterShapeProducer.cc)
defines the shape instances. The [R9 implementation](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEgamma/EgammaHLTProducers/plugins/EgammaHLTR9IDProducer.cc)
also supplies `r95x5`, a different instance from the selected standard R9.
The [HCAL producer](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEgamma/EgammaHLTProducers/plugins/EgammaHLTHcalVarProducerFromRecHit.cc)
stores H, despite its label containing `HoverE`.
`ntuplizer.divide_by_candidate_energy: [hoe, hgcal_hoe]` supplies both divisions explicitly.
Nonpositive or nonfinite normalization energy fails event processing.

`sMajor` and `sMinor` come from `EcalClusterTools::cluster2ndMoments` of the ECAL
supercluster seed and its rechits. The producer writes zeros for non-ECAL seeds;
these are not HGCal shower-shape definitions. `ntuplizer.map_regions` marks those
variables as barrel-only and HGCal variables as endcap-only. The ntuple replaces
out-of-region placeholders by NaN with `<name>_valid=0`; active map values must
be present and finite. Presence in source does not prove a particular
sample contains nonzero valid values; job inspection records per-variable counts
and extrema.

The [second-moment calculation](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/RecoEcal/EgammaCoreTools/interface/EcalClusterTools.h)
also returns zero moments for an empty rechit collection or no matching seed
rechits. Thus a zero sum does not by itself identify an HGCal placeholder or a
CMSSW compatibility problem. The asymmetry ratio is undefined for a nonpositive
sum; direct distribution plots retain the raw moments and report exclusions from
the ratio separately. Determining the cause in a particular sample requires its
seed/rechit information.

Before writing each event, the ntuplizer performs one-to-one nearest-dR generator
matching. For photons it projects the generated flight direction from the decay
vertex to the configured barrel cylinder or HGCal endcap disk and compares to the supercluster
direction. Generator fiducial flags and unmatched generators are retained.
No prompt impact-parameter or pixel-match selection is imposed. Plotting uses
the stored match fields and does not repeat matching.

For D110, the
[geometry XML list](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Geometry/CMSCommonData/python/cmsExtendedGeometryRun4D110XML_cfi.py)
loads HGCal v17. The
[v17 constants](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/Geometry/HGCalCommonData/data/hgcal/v17/hgcal.xml)
define zHGCalEE1=zPosV0=3210.5 mm, rMinHGCalEE1=314.0 mm and
rMaxHGCalEE1=rPosV0=1523.3 mm. These nominal front-envelope dimensions are recorded
in the matching YAML in cm. They do not model shower depth or material transport.

The [ECAL isolation config](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltEgammaEcalPFClusterIsoUnseeded_cfi.py),
[HCAL isolation config](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltEgammaHcalPFClusterIsoUnseeded_cfi.py),
and [track isolation config](https://github.com/cms-sw/cmssw/blob/CMSSW_17_0_0/HLTrigger/Configuration/python/HLT_75e33/modules/hltEgammaHollowTrackIsoUnseeded_cfi.py)
provide the cones, thresholds and footprint rules. These definitions must stay
consistent between training and inference. Equivalence to every original slide
observable has not been established.

## Runtime and validation

The `prebuilt` runtime compiles once with `cmsrel`, `cmsenv` and `scram b`.
Clone the repository directly into `$CMSSW_BASE/src/Displaced_EGM_HLT`.
`Ntuplizer/plugins/BuildFile.xml` is then at the standard
`Subsystem/Package/plugins` depth described in the
[CMS coding rules](https://cms-sw.github.io/cms_coding_rules.html).
SCRAM builds the checked-out source in place.
Workers activate that area with `scram runtime -sh` and return to scratch.
`prepare` snapshots the ntuplizer source/library checksums; changes invalidate
the farm and local-test receipts. Keep custom CMSSW dependencies unchanged too.

Inspect these artifacts after the README's local test:

- `input_provenance.txt`, `event_content.txt`: input history and products.
- `replay_base.py`, `replay_config.py`: generated and final configurations.
- `replay_metadata.json`: resolved GlobalTag, overrides and feature modules.
- `worker.log`, `FrameworkJobReport.xml`: processing evidence.
- `inspection.json`, `ntuple.root`: event/candidate counts and checked branches.

A clean local run checks the exercised file and events. Compare multiplicities,
feature distributions, matching and prompt/LLP efficiencies before interpreting
a release change. Require a Condor pilot with ROOT, provenance and receipt on EOS
before full production. The 20_1_0_pre5 build and plugin registration succeeded,
but the GMSB local test failed during input-file initialization as described
above. The 17_0_0 profile still requires a plugin build, a successful generated
job shell for each sample, and a Condor pilot. No 17_0_0 sample-processing or EOS
validation result is recorded here.

## Other input profiles

Use a separate YAML and campaign for another release/menu. `cmssw.mode: existing`
consumes persisted EgammaObjects and their supercluster references without reconstruction. A newer reader alone
does not update their algorithms. Plain MiniAOD or NanoAOD cannot replace missing
HLT products or the RAW/digi inputs needed for this replay.

Custom `replay_pset` files must accept `inputFiles`, `outputFile` and `maxEvents`
through `VarParsing('analysis')`. The bundled pset also reads `resolved.json`.
Keep referenced products and generator ancestry; avoid trigger-dependent output
selection. Optional `cmssw.runtime: scratch` builds a separate area for each job.
