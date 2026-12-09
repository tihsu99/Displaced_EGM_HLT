#ifndef Displaced_EGM_HLT_Ntuplizer_PhotonMatching_h
#define Displaced_EGM_HLT_Ntuplizer_PhotonMatching_h

#include <algorithm>
#include <cmath>
#include <limits>
#include <tuple>
#include <utility>
#include <vector>

namespace displacedegm {
struct Direction {
  double eta = 0., phi = 0.;
  bool valid = false;
  int region = 0;  // 0: unspecified, 1: barrel, 2: endcap.
};

struct Region {
  int id;
  double absEtaMin, absEtaMax;
};

inline int regionAt(double eta, const std::vector<Region>& regions) {
  for (const auto& region : regions)
    if (std::abs(eta) >= region.absEtaMin && std::abs(eta) < region.absEtaMax) return region.id;
  return 0;
}

inline Direction atBarrel(double x, double y, double z, double eta, double phi,
                          double radius, double halfLength) {
  if (std::hypot(x, y) >= radius || std::abs(z) >= halfLength) return {};
  const double ux = std::cos(phi), uy = std::sin(phi), dot = x * ux + y * uy;
  const double distance = -dot + std::sqrt(dot * dot + radius * radius - x * x - y * y);
  const double hitZ = z + distance * std::sinh(eta);
  if (std::abs(hitZ) >= halfLength) return {};
  return {std::asinh(hitZ / radius), std::atan2(y + distance * uy, x + distance * ux), true};
}

inline Direction atCalorimeter(double x, double y, double z, double eta, double phi,
                               double radius, double halfLength, double endcapZ,
                               double endcapRMin, double endcapRMax) {
  // Fiducial decay volume is upstream of the nominal calorimeter surfaces.
  if (std::hypot(x, y) >= radius || std::abs(z) >= endcapZ) return {};
  const double ux = std::cos(phi), uy = std::sin(phi), uz = std::sinh(eta);
  const double dot = x * ux + y * uy;
  const double barrelT = -dot + std::sqrt(dot * dot + radius * radius - x * x - y * y);
  const double barrelZ = z + barrelT * uz;
  double firstT = std::numeric_limits<double>::infinity();
  Direction result;
  if (barrelT > 0. && std::abs(barrelZ) < halfLength) {
    firstT = barrelT;
    result = {std::asinh(barrelZ / radius), std::atan2(y + barrelT * uy, x + barrelT * ux), true, 1};
  }
  if (uz != 0.) {
    const double planeZ = std::copysign(endcapZ, uz), t = (planeZ - z) / uz;
    const double hitX = x + t * ux, hitY = y + t * uy, hitR = std::hypot(hitX, hitY);
    if (t > 0. && t < firstT && hitR >= endcapRMin && hitR < endcapRMax)
      result = {std::asinh(planeZ / hitR), std::atan2(hitY, hitX), true, 2};
  }
  return result;
}

// Greedy nearest-dR matching, with each candidate and generator used at most once.
inline std::vector<std::pair<int, double>> matchUnique(const std::vector<Direction>& reco,
                                                      const std::vector<Direction>& gen,
                                                      double maxDR) {
  std::vector<std::tuple<double, unsigned, unsigned>> pairs;
  for (unsigned ci = 0; ci < reco.size(); ++ci) {
    for (unsigned gi = 0; gi < gen.size(); ++gi) {
      if (!reco[ci].valid || !gen[gi].valid) continue;
      if (reco[ci].region && gen[gi].region && reco[ci].region != gen[gi].region) continue;
      const double dr = std::hypot(reco[ci].eta - gen[gi].eta,
                                   std::remainder(reco[ci].phi - gen[gi].phi, 2. * std::acos(-1.)));
      if (dr < maxDR) pairs.emplace_back(dr, ci, gi);
    }
  }
  std::sort(pairs.begin(), pairs.end());
  std::vector<std::pair<int, double>> result(reco.size(), {-1, -1.});
  std::vector<bool> used(gen.size(), false);
  for (const auto& [dr, ci, gi] : pairs) {
    if (result[ci].first < 0 && !used[gi]) {
      result[ci] = {static_cast<int>(gi), dr};
      used[gi] = true;
    }
  }
  return result;
}
}  // namespace displacedegm
#endif
