"""Repeat the ntuplizer's one-to-one matching at different calorimeter depths."""
import numpy as np


SCAN_BRANCHES = {"gen_phi", "gen_calo_valid", "gen_calo_eta", "gen_calo_phi", "sc_eta", "sc_phi"}


def scan_settings(cfg, contract):
    matching = contract["ntuplizer"]["matching"]
    if contract["schema_version"] != 3 or matching.get("direction") != "calorimeter":
        raise ValueError("--scan requires schema-3 photon ntuples with calorimeter matching")
    if not cfg.get("regions") or set(cfg["regions"]) - {"barrel", "endcap"}:
        raise ValueError("--scan requires barrel and/or endcap regions")
    if not isinstance(cfg.get("scan"), dict):
        raise ValueError("Configure scan.depth_cm and scan.max_dr in the reconstruction YAML")
    settings = {}
    for key, reference in [("depth_cm", 0.), ("max_dr", matching["max_dr"])]:
        values = cfg["scan"].get(key)
        if not isinstance(values, list) or not values or any(
                type(v) not in (int, float) or not np.isfinite(v) or v < 0 or (key == "max_dr" and v == 0)
                for v in [reference, *values]):
            raise ValueError(f"Invalid scan.{key}: require nonnegative depths and positive delta-R cuts")
        settings[key] = sorted({float(v) for v in [reference, *values]})
    return settings


def projected_coordinates(event, gen, region, matching, depth):
    """Continue each photon ray to a larger radius or a more distant endcap plane."""
    if depth == 0:
        return event["gen_calo_eta"][gen], event["gen_calo_phi"][gen]
    x, y, z = (event[key][gen] for key in ("gen_vx", "gen_vy", "gen_vz"))
    phi = event["gen_phi"][gen]
    ux, uy, uz = np.cos(phi), np.sin(phi), np.sinh(event["gen_eta"][gen])
    if region == "barrel":
        radius = matching["ecal_radius_cm"] + depth
        dot = x * ux + y * uy
        t = -dot + np.sqrt(dot**2 + radius**2 - x**2 - y**2)
        hit_z = z + t * uz
    else:
        hit_z = np.copysign(matching["endcap_z_cm"] + depth, uz)
        if (uz == 0).any():
            raise ValueError("Endcap photon has zero longitudinal momentum")
        t = (hit_z - z) / uz
    hit_x, hit_y = x + t * ux, y + t * uy
    # The front face already determined acceptance. Do not cut on the shifted hit.
    with np.errstate(divide="ignore"):
        eta = np.arcsinh(hit_z / np.hypot(hit_x, hit_y))
    return eta, np.arctan2(hit_y, hit_x)


def unique_distances(reco_eta, reco_phi, gen_eta, gen_phi, max_dr):
    """Mirror PhotonMatching.h, sorting pairs by (delta-R, reco index, gen index)."""
    dphi = (reco_phi[:, None] - gen_phi + np.pi) % (2 * np.pi) - np.pi
    dr = np.hypot(reco_eta[:, None] - gen_eta, dphi)
    reco, gen = np.nonzero(dr < max_dr)
    used = np.zeros(len(reco_eta), dtype=bool)
    distance = np.full(len(gen_eta), np.inf)
    for k in np.argsort(dr[reco, gen], kind="stable"):
        i, j = reco[k], gen[k]
        if not used[i] and np.isinf(distance[j]):
            distance[j] = dr[i, j]
            used[i] = True
    return distance


def scan_distances(event, selected, region, ntuplizer, settings):
    """Return one distance per depth and denominator photon, including misses."""
    region_id = ntuplizer["selection"]["regions"][region]["id"]
    arrays = {}
    for key in SCAN_BRANCHES | {"gen_vx", "gen_vy", "gen_vz", "gen_eta"}:
        values = np.asarray(event[key], dtype=float)
        size = len(event["pt"]) if key.startswith("sc_") else len(event["gen_pt"])
        if values.shape != (size,):
            raise ValueError(f"Misaligned scan branch: {key}")
        arrays[key] = values

    # Matching precedes the gen pT and ancestry cuts in EGMNtuplizer.
    gen = np.flatnonzero(np.asarray(event["gen_region"]) == region_id)
    reco = np.flatnonzero(np.asarray(event["region"]) == region_id)
    if (np.any(np.abs(np.asarray(event["gen_pdg_id"])[gen]) != 22)
            or np.any(arrays["gen_calo_valid"][gen] != 1)
            or not all(np.isfinite(arrays[key][gen]).all() for key in ("gen_phi", "gen_calo_eta", "gen_calo_phi"))
            or not all(np.isfinite(arrays[key][reco]).all() for key in ("sc_eta", "sc_phi"))):
        raise ValueError(f"Invalid {region} matching inputs")
    distances = np.full((len(settings["depth_cm"]), len(selected)), np.inf)
    if not len(selected) or not len(reco):
        return distances
    positions = np.searchsorted(gen, selected)
    for row, depth in enumerate(settings["depth_cm"]):
        eta, phi = projected_coordinates(arrays, gen, region, ntuplizer["matching"], depth)
        matched = unique_distances(arrays["sc_eta"][reco], arrays["sc_phi"][reco],
                                   eta, phi, max(settings["max_dr"]))
        distances[row] = matched[positions]
    return distances
