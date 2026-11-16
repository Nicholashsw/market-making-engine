#include "catch.hpp"
#include "../backtest/BacktestDriver.hpp"
#include "../strategy/MarketMaker.hpp"
#include "temp_file.hpp"

#include <fstream>
#include <memory>
#include <sstream>

using namespace lmm;

namespace {

// A deterministic wobbling feed with a 4-tick spread, so the market maker
// gets filled.
std::vector<TopOfBookEvent> make_feed(int n) {
    std::vector<TopOfBookEvent> md;
    for (int i = 0; i < n; ++i) {
        Price mid = 10000 + ((i / 5) % 8) - 4;
        md.push_back({static_cast<Timestamp>(i) * 1'000'000, 0,
                      mid - 2, 100, mid + 2, 100});
    }
    return md;
}

struct RunOutput {
    BacktestResult result;
    std::string pnl_csv;
    std::string trades_csv;
};

std::string slurp(const std::string& path) {
    std::ifstream in(path);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

// Same wiring as apps/run_backtest.cpp with fixed parameters.
RunOutput run_once(const std::vector<TopOfBookEvent>& md) {
    TempFile pnl(""), trades("");

    BacktestConfig bt{};
    bt.sym = 0;
    bt.tick_size = 1.0;
    bt.pnl_csv_path = pnl.path;
    bt.trades_csv_path = trades.path;

    SimulatorConfig sim_cfg{};
    RiskLimits lim{};
    lim.max_position = 200;
    lim.max_order_size = 100;
    lim.max_open_qty = 500;
    lim.max_drawdown_ticks = 1e12;

    OMS oms([](const Event&) {});
    RiskManager risk(lim, oms);
    BacktestDriver* driver_ptr = nullptr;
    ExchangeSimulator sim(sim_cfg, [&driver_ptr](Timestamp ts, Event e) {
        if (driver_ptr) driver_ptr->accept_sim_event(ts, std::move(e));
    });

    MMConfig mm{};
    mm.sym = 0;
    mm.half_spread = 2;
    mm.min_spread = 1;
    mm.quote_size = 10;
    mm.max_position = lim.max_position;
    mm.inv_skew = 0.01;
    mm.requote_thresh = 1;

    BacktestDriver driver(bt, std::make_unique<MarketMaker>(mm, oms, risk),
                          oms, risk, sim);
    driver_ptr = &driver;
    oms.set_send([&driver](const Event& e) { driver.accept_oms_event(e); });

    RunOutput out;
    out.result = driver.run(md);
    out.pnl_csv = slurp(pnl.path);
    out.trades_csv = slurp(trades.path);
    return out;
}

} // namespace

TEST_CASE("backtest of the same feed twice gives identical results",
          "[backtest]") {
    auto md = make_feed(2000);
    RunOutput a = run_once(md);
    RunOutput b = run_once(md);

    REQUIRE(a.result.md_events == 2000);
    REQUIRE(a.result.orders_submitted > 0);
    REQUIRE(a.result.fills > 0);   // otherwise the checks below prove little

    REQUIRE(a.result.fills == b.result.fills);
    REQUIRE(a.result.orders_submitted == b.result.orders_submitted);
    REQUIRE(a.result.ending_position == b.result.ending_position);
    REQUIRE(a.result.realized_pnl_ticks == b.result.realized_pnl_ticks);
    REQUIRE(a.result.total_pnl_ticks == b.result.total_pnl_ticks);
    REQUIRE(a.pnl_csv == b.pnl_csv);
    REQUIRE(a.trades_csv == b.trades_csv);
}

TEST_CASE("backtest ending position equals the sum of signed fills",
          "[backtest]") {
    RunOutput r = run_once(make_feed(2000));

    std::istringstream in(r.trades_csv);
    std::string line;
    std::getline(in, line);   // header
    long long signed_sum = 0;
    std::size_t rows = 0;
    while (std::getline(in, line)) {
        // ts_ns,order_id,side,px_ticks,qty
        std::vector<std::string> c;
        std::stringstream ls(line);
        for (std::string f; std::getline(ls, f, ',');) c.push_back(f);
        REQUIRE(c.size() == 5);
        long long qty = std::stoll(c[4]);
        signed_sum += (c[2] == "B") ? qty : -qty;
        ++rows;
    }
    REQUIRE(rows == r.result.fills);
    REQUIRE(r.result.ending_position == signed_sum);
}
