#pragma once

// Market-by-order records as written by tools/mbo_export.py: every Databento MBO record of one
// contract for one UTC day, in file (sequence) order, 48 bytes each, little-endian.

#include <cstdint>
#include <string>
#include <vector>

namespace lmm {

struct MboRec {
    std::uint64_t ts_recv;    // Databento capture time, ns since epoch
    std::uint64_t ts_event;   // matching-engine time, ns since epoch
    std::uint64_t order_id;
    std::int64_t  price;      // 1e-9 units; INT64_MAX = undefined
    std::uint32_t size;
    std::uint32_t sequence;
    char          action;     // A add, C cancel, M modify, F fill, T trade, R clear, N none
    char          side;       // B bid, A ask, N none
    std::uint8_t  flags;
    char          pad[5];
};
static_assert(sizeof(MboRec) == 48, "layout must match tools/mbo_export.py");

inline constexpr std::uint8_t kFlagLast     = 128;  // last record of an exchange event
inline constexpr std::uint8_t kFlagSnapshot = 32;
inline constexpr std::int64_t kUndefPrice   = INT64_MAX;

// Reads the whole file. Throws std::runtime_error if it cannot be read or is not a whole
// number of records.
std::vector<MboRec> load_mbo(const std::string& path);

} // namespace lmm
