#!/usr/bin/env bash
# Replay throughput benchmark.
#
# Builds a Release binary, generates seeded feeds of increasing size, replays
# each one several times with file output disabled, and writes the median
# wall time per size to bench/results/<host>-<date>.csv together with the
# machine details needed to compare runs.
#
# Usage: tools/bench_replay.sh [runs] [sizes...]
#   tools/bench_replay.sh                 # 3 runs, default sizes
#   tools/bench_replay.sh 5 100000 1000000

set -euo pipefail
cd "$(dirname "$0")/.."

RUNS=${1:-3}
shift || true
SIZES=("$@")
[ ${#SIZES[@]} -eq 0 ] && SIZES=(5000 20000 50000 100000 1000000)

cmake -S . -B build -DCMAKE_BUILD_TYPE=Release >/dev/null
cmake --build build -j --target run_backtest >/dev/null

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Same config as default.ini, but quiet and without CSV output so the
# timing reflects the engine rather than disk writes.
sed -e 's/^log_level.*/log_level = warn/' \
    -e 's/^pnl_csv.*/pnl_csv =/' \
    -e 's/^trades_csv.*/trades_csv =/' data/default.ini > "$WORK/bench.ini"

CPU=$(lscpu 2>/dev/null | awk -F: '/Model name/ {gsub(/^ +/, "", $2); print $2; exit}')
[ -z "$CPU" ] && CPU=$(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown)
CXX_VER=$(${CXX:-c++} --version | head -1)
COMMIT=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)

mkdir -p bench/results
OUT="bench/results/$(hostname -s)-$(date +%Y%m%d).csv"
{
    echo "# cpu: $CPU"
    echo "# cores: $(getconf _NPROCESSORS_ONLN)"
    echo "# compiler: $CXX_VER"
    echo "# commit: $COMMIT"
    echo "events,orders,median_s,events_per_s"
} > "$OUT"

for n in "${SIZES[@]}"; do
    python3 tools/generate_feed.py "$WORK/feed_$n.csv" "$n" >/dev/null
    times=()
    for _ in $(seq "$RUNS"); do
        s=$(python3 -c 'import time; print(time.perf_counter())')
        ./build/run_backtest "$WORK/bench.ini" "$WORK/feed_$n.csv" > "$WORK/out.txt" 2>&1
        e=$(python3 -c 'import time; print(time.perf_counter())')
        times+=("$(python3 -c "print($e - $s)")")
    done
    median=$(printf '%s\n' "${times[@]}" | sort -g | awk '{a[NR]=$1} END {print a[int((NR+1)/2)]}')
    orders=$(awk -F: '/orders submitted/ {gsub(/ /, "", $2); print $2}' "$WORK/out.txt")
    rate=$(python3 -c "print(round($n / $median))")
    echo "$n,$orders,$median,$rate" >> "$OUT"
    printf '%10s events  %10s orders  median %8.3f s  %10s events/s\n' "$n" "$orders" "$median" "$rate"
done

echo "wrote $OUT"
