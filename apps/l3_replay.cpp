// Order-level replay of one contract-day exported by tools/mbo_export.py.
//
//   l3_replay validate MBO.bin TICK_1E9 SYMBOL WIN_START_NS WIN_END_NS TOB_OUT TRADES_OUT
//
//   l3_replay cancelpos MBO.bin TICK_1E9 WIN_START_NS WIN_END_NS
//   l3_replay shadow   MBO.bin TICK_1E9 WIN_START_NS WIN_END_NS EVERY CDF_CSV RHO SUMMARY_OUT [ORDERS_OUT]
//
// validate: rebuilds the L3 book, prints the reconstruction counters as one JSON line and writes
// the top of book and trades inside the window in the format of tools/mbo_feed.py, so the L1
// feed derived here can be compared row for row with the published one.
//
// cancelpos: for every true cancellation (not the C that follows a fill) at the best price, the
// share of the queue ahead of the cancelled order, z = ahead / queue, in 20 bins weighted by
// the cancelled size. Printed as one CSV line of 20 counts. Calibrates the L2 model.
//
// shadow: every EVERY-th real order that joins the best bid or offer is copied into each
// execution model at the moment it arrives, as a hypothetical order of the same size and price.
// The real order's fate (filled or not, when, how much) is known from the MBO stream, so each
// model's prediction can be scored against what happened. The copy is cancelled in the models
// when the real order is cancelled, modified (other than the size-down after a partial fill),
// loses priority, or the window ends. Writes one row per model
// with fill agreement, false and missed fills, fill-time error and queue-ahead error.

#include "../market_data/MboFile.hpp"
#include "../orderbook/L3Book.hpp"
#include "../simulator/QueueModels.hpp"
#include <algorithm>
#include <cmath>
#include <memory>
#include <unordered_map>
#include <vector>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>
#include <tuple>

using namespace lmm;

namespace lmm { int quote_main(int argc, char** argv); }

namespace {

void print_stats(const L3Stats& s, std::size_t live, double secs) {
    std::printf("{\"records\":%llu,\"adds\":%llu,\"cancels\":%llu,\"modifies\":%llu,\"fills\":%llu,"
                "\"trades\":%llu,\"clears\":%llu,\"cancel_after_fill\":%llu,\"cancel_voluntary\":%llu,"
                "\"modify_keep\":%llu,\"modify_after_fill\":%llu,\"modify_lose\":%llu,\"unknown_cancel\":%llu,\"unknown_modify\":%llu,"
                "\"unknown_fill\":%llu,\"fill_aggressor_modify\":%llu,\"fill_head\":%llu,\"fill_not_head\":%llu,\"fill_exceeds_visible\":%llu,"
                "\"fill_not_head_qty_ahead\":%lld,\"blocker_cancel_same_ts\":%llu,\"blocker_cancel_later\":%llu,"
                "\"blocker_fill_later\":%llu,\"blocker_modify_later\":%llu,\"trade_side_none\":%llu,"
                "\"boundaries\":%llu,\"crossed_boundaries\":%llu,\"live_orders_end\":%zu,\"seconds\":%.3f}\n",
                (unsigned long long)s.records, (unsigned long long)s.adds, (unsigned long long)s.cancels,
                (unsigned long long)s.modifies, (unsigned long long)s.fills, (unsigned long long)s.trades,
                (unsigned long long)s.clears, (unsigned long long)s.cancel_after_fill,
                (unsigned long long)s.cancel_voluntary, (unsigned long long)s.modify_keep, (unsigned long long)s.modify_after_fill,
                (unsigned long long)s.modify_lose, (unsigned long long)s.unknown_cancel,
                (unsigned long long)s.unknown_modify, (unsigned long long)s.unknown_fill, (unsigned long long)s.fill_aggressor_modify,
                (unsigned long long)s.fill_head, (unsigned long long)s.fill_not_head,
                (unsigned long long)s.fill_exceeds_visible, (long long)s.fill_not_head_qty_ahead,
                (unsigned long long)s.blocker_cancel_same_ts, (unsigned long long)s.blocker_cancel_later,
                (unsigned long long)s.blocker_fill_later, (unsigned long long)s.blocker_modify_later,
                (unsigned long long)s.trade_side_none, (unsigned long long)s.boundaries,
                (unsigned long long)s.crossed_boundaries, live, secs);
}

int validate(int argc, char** argv) {
    if (argc != 9) { std::cerr << "usage: l3_replay validate MBO.bin TICK SYMBOL WIN_START WIN_END TOB_OUT TRADES_OUT\n"; return 2; }
    const std::string sym = argv[4];
    const auto w0 = std::strtoull(argv[5], nullptr, 10), w1 = std::strtoull(argv[6], nullptr, 10);
    auto t0 = std::chrono::steady_clock::now();
    auto recs = load_mbo(argv[2]);
    L3Book book(std::strtoll(argv[3], nullptr, 10));
    std::ofstream qf(argv[7]), tf(argv[8]);
    qf << "ts_ns,symbol,bid_px,bid_sz,ask_px,ask_sz\n";
    tf << "ts_ns,symbol,side,px,sz\n";
    std::tuple<Price, Qty, Price, Qty> last{-1, -1, -1, -1};
    for (const auto& r : recs) {
        const bool in_win = r.ts_recv >= w0 && r.ts_recv < w1;
        // A trade is written against the book before the record is applied (T does not change it).
        if (in_win && r.action == 'T' && (r.side == 'A' || r.side == 'B') && r.price != kUndefPrice)
            tf << r.ts_recv << ',' << sym << ',' << (r.side == 'B' ? 'B' : 'S') << ','
               << book.to_ticks(r.price) << ',' << r.size << '\n';
        book.apply(r);
        if (!in_win || !(r.flags & kFlagLast) || !book.has_bid() || !book.has_ask()) continue;
        Price bb = book.best_bid(), ba = book.best_ask();
        if (bb >= ba) continue;
        std::tuple<Price, Qty, Price, Qty> row{bb, book.level_total(Side::Buy, bb), ba, book.level_total(Side::Sell, ba)};
        if (row == last) continue;
        last = row;
        qf << r.ts_recv << ',' << sym << ',' << bb << ',' << std::get<1>(row) << ',' << ba << ',' << std::get<3>(row) << '\n';
    }
    double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    print_stats(book.stats(), book.live_orders(), secs);
    return 0;
}

int cancelpos(int argc, char** argv) {
    if (argc != 6) { std::cerr << "usage: l3_replay cancelpos MBO.bin TICK WIN_START WIN_END\n"; return 2; }
    const auto w0 = std::strtoull(argv[4], nullptr, 10), w1 = std::strtoull(argv[5], nullptr, 10);
    auto recs = load_mbo(argv[2]);
    L3Book book(std::strtoll(argv[3], nullptr, 10));
    std::vector<double> bins(20, 0.0);
    for (const auto& r : recs) {
        if (r.action == 'C' && r.ts_recv >= w0 && r.ts_recv < w1) {
            const L3Order* o = book.find(r.order_id);
            bool at_best = o && (o->side == Side::Buy ? book.has_bid() && o->px == book.best_bid()
                                                      : book.has_ask() && o->px == book.best_ask());
            if (at_best && o->pending == 0) {
                Qty queue = book.ahead_of(o->side, o->px, UINT64_MAX);
                Qty ahead = book.ahead_of(o->side, o->px, o->key);
                if (queue > 0) {
                    auto b = std::min<std::size_t>(19, static_cast<std::size_t>(20.0 * ahead / queue));
                    bins[b] += std::min<Qty>(r.size, o->size);
                }
            }
        }
        book.apply(r);
    }
    for (std::size_t i = 0; i < bins.size(); ++i) std::printf(i ? ",%.0f" : "%.0f", bins[i]);
    std::printf("\n");
    return 0;
}

struct ModelScore {
    std::uint64_t n = 0, real_filled = 0, model_filled = 0, both = 0, false_fill = 0, missed = 0;
    Qty real_qty = 0, model_qty = 0;
    std::vector<double> dt_us;            // model first fill - real first fill, both filled
    double ahead_abs = 0, ahead_err = 0;  // over samples at prints at the order's price
    std::uint64_t ahead_n = 0;
};

int shadow(int argc, char** argv) {
    if (argc != 10 && argc != 11) {
        std::cerr << "usage: l3_replay shadow MBO.bin TICK WIN_START WIN_END EVERY CDF_CSV RHO SUMMARY_OUT [ORDERS_OUT]\n";
        return 2;
    }
    const auto w0 = std::strtoull(argv[4], nullptr, 10), w1 = std::strtoull(argv[5], nullptr, 10);
    const long every = std::strtol(argv[6], nullptr, 10);
    auto recs = load_mbo(argv[2]);
    L3Book book(std::strtoll(argv[3], nullptr, 10));

    std::vector<std::unique_ptr<ExecModel>> models;
    models.push_back(std::make_unique<L1Model>(L1Rule::Touch));
    models.push_back(std::make_unique<L1Model>(L1Rule::Through));
    models.push_back(std::make_unique<L1Model>(L1Rule::QueueBehind));
    models.push_back(std::make_unique<L1Model>(L1Rule::QueueProportional));
    models.push_back(std::make_unique<L2ProbModel>(CancelCdf{}));
    models.push_back(std::make_unique<L2ProbModel>(CancelCdf::load(argv[7])));
    models.push_back(std::make_unique<L2ProbModel>(CancelCdf{}, std::stod(argv[8])));
    models.push_back(std::make_unique<L3Model>());
    const std::vector<std::string> names{"touch", "through", "queue-behind", "queue-proportional",
                                         "l2-uniform", "l2-prob", "l2-age", "l3"};
    const std::size_t M = models.size();
    auto* l3 = static_cast<L3Model*>(models.back().get());

    struct Sh {
        Side side; Price px; Qty qty; Timestamp t0; std::uint64_t key;
        Qty ahead0; Qty real_qty = 0; Timestamp real_first = -1;
        std::vector<Qty> mq; std::vector<Timestamp> mfirst;
    };
    std::unordered_map<std::uint64_t, Sh> live;
    std::vector<ModelScore> score(M);
    std::ofstream orders;
    if (argc == 11) {
        orders.open(argv[10]);
        orders << "oid,side,px,qty,t0_ns,end_ns,censored,ahead0,real_qty,real_first_ns";
        for (auto& n : names) orders << ',' << n << "_qty," << n << "_first_ns";
        orders << '\n';
    }

    auto finish = [&](std::uint64_t oid, Timestamp end, bool censored) {
        auto it = live.find(oid);
        if (it == live.end()) return;
        Sh& s = it->second;
        for (std::size_t k = 0; k < M; ++k) {
            models[k]->cancel(oid);
            auto& sc = score[k];
            bool rf = s.real_qty > 0, mf = s.mq[k] > 0;
            ++sc.n; sc.real_filled += rf; sc.model_filled += mf; sc.both += rf && mf;
            sc.false_fill += mf && !rf; sc.missed += rf && !mf;
            sc.real_qty += s.real_qty; sc.model_qty += s.mq[k];
            if (rf && mf) sc.dt_us.push_back((s.mfirst[k] - s.real_first) / 1e3);
        }
        if (orders.is_open()) {
            orders << oid << ',' << (s.side == Side::Buy ? 'B' : 'S') << ',' << s.px << ',' << s.qty << ','
                   << s.t0 << ',' << end << ',' << censored << ',' << s.ahead0 << ',' << s.real_qty << ',' << s.real_first;
            for (std::size_t k = 0; k < M; ++k) orders << ',' << s.mq[k] << ',' << s.mfirst[k];
            orders << '\n';
        }
        live.erase(it);
    };

    long seen = 0;
    Timestamp last_ts = 0;
    for (const auto& r : recs) {
        const auto ts = static_cast<Timestamp>(r.ts_event);
        const bool in_win = r.ts_recv >= w0 && r.ts_recv < w1;
        if (!in_win && !live.empty() && r.ts_recv >= w1) {
            std::vector<std::uint64_t> ids;
            for (auto& [id, s] : live) ids.push_back(id);
            for (auto id : ids) finish(id, last_ts, true);
        }
        last_ts = ts;
        // A real order joining the best queue becomes a shadow before it is applied, so every
        // model sees the book it joined.
        if (in_win && r.action == 'A' && !(r.flags & kFlagSnapshot) && (r.side == 'A' || r.side == 'B')) {
            Side s = r.side == 'B' ? Side::Buy : Side::Sell;
            Price px = book.to_ticks(r.price);
            bool at_best = s == Side::Buy ? book.has_bid() && px == book.best_bid()
                                          : book.has_ask() && px == book.best_ask();
            if (at_best && seen++ % every == 0) {
                SimOrder o{r.order_id, s, px, static_cast<Qty>(r.size)};
                std::uint64_t key = book.reserve_key();
                Sh sh{s, px, o.qty, ts, 0, book.ahead_of(s, px, key), 0, -1, {}, {}};
                sh.mq.assign(M, 0); sh.mfirst.assign(M, -1);
                for (std::size_t k = 0; k + 1 < M; ++k) models[k]->submit(o, ts, book);
                l3->submit_with_key(o, key);
                live.emplace(r.order_id, std::move(sh));
            }
        }
        // Queue-ahead error, sampled at each print at a shadow's price before the models see it.
        if (r.action == 'T' && (r.side == 'A' || r.side == 'B') && r.price != kUndefPrice && !live.empty()) {
            Side passive = r.side == 'B' ? Side::Sell : Side::Buy;
            Price tp = book.to_ticks(r.price);
            for (auto& [oid, s] : live) {
                if (s.side != passive || s.px != tp) continue;
                const L3Order* ro = book.find(oid);
                if (!ro) continue;
                double truth = static_cast<double>(book.ahead_of(s.side, s.px, ro->key));
                for (std::size_t k = 0; k < M; ++k) {
                    auto est = models[k]->ahead(oid, book);
                    if (!est) continue;
                    double e = static_cast<double>(*est) - truth;
                    score[k].ahead_abs += std::abs(e); score[k].ahead_err += e; ++score[k].ahead_n;
                }
            }
        }
        // A size change of the real order that is not the M after a partial fill: the copy would
        // no longer be the same order, so it ends here.
        bool voluntary_modify = false;
        if (r.action == 'M' && live.count(r.order_id)) {
            const L3Order* o = book.find(r.order_id);
            voluntary_modify = o && o->pending == 0;
        }
        const L3Order* filled = book.apply(r);
        // The real order's own outcome.
        auto it = live.find(r.order_id);
        bool end_now = false;
        if (it != live.end()) {
            if (r.action == 'F' && !filled) {
                end_now = true;   // traded as an aggressor after a modify across the spread: it left the queue
            } else if (r.action == 'F') {
                it->second.real_qty += r.size;
                if (it->second.real_first < 0) it->second.real_first = ts;
            } else if (r.action == 'C' || r.action == 'M') {
                const L3Order* o = book.find(r.order_id);
                if (it->second.key == 0 && o) it->second.key = o->key;
                end_now = !o || (r.action == 'M' && o->px != it->second.px);
            }
            if (r.action == 'A') { const L3Order* o = book.find(r.order_id); if (o) it->second.key = o->key; }
            if (r.action == 'M' && !end_now) {
                const L3Order* o = book.find(r.order_id);
                end_now = o && o->key != it->second.key;   // lost priority
            }
        }
        for (std::size_t k = 0; k < M; ++k) {
            models[k]->on_record(r, book, filled);
            for (const auto& f : models[k]->fills) {
                auto s = live.find(f.id);
                if (s == live.end()) continue;
                Qty q = std::min(f.qty, s->second.qty - s->second.mq[k]);
                if (q <= 0) continue;
                s->second.mq[k] += q;
                if (s->second.mfirst[k] < 0) s->second.mfirst[k] = f.ts;
            }
            models[k]->fills.clear();
        }
        if (end_now || voluntary_modify) finish(r.order_id, ts, false);
        if (r.action == 'R') {
            std::vector<std::uint64_t> ids;
            for (auto& [id, s] : live) ids.push_back(id);
            for (auto id : ids) finish(id, ts, true);
        }
    }
    {
        std::vector<std::uint64_t> ids;
        for (auto& [id, s] : live) ids.push_back(id);
        for (auto id : ids) finish(id, last_ts, true);
    }

    std::ofstream out(argv[9]);
    out << "model,n,real_filled,model_filled,both,false_fill,missed,real_qty,model_qty,"
           "dt_us_median,dt_us_p10,dt_us_p90,dt_us_mean_abs,ahead_mae,ahead_bias,ahead_n\n";
    for (std::size_t k = 0; k < M; ++k) {
        auto& sc = score[k];
        auto pct = [&](double p) {
            if (sc.dt_us.empty()) return std::nan("");
            auto v = sc.dt_us;
            auto i = static_cast<std::size_t>(p * static_cast<double>(v.size() - 1));
            std::nth_element(v.begin(), v.begin() + static_cast<long>(i), v.end());
            return v[i];
        };
        double mabs = 0;
        for (double d : sc.dt_us) mabs += std::abs(d);
        if (!sc.dt_us.empty()) mabs /= static_cast<double>(sc.dt_us.size());
        out << names[k] << ',' << sc.n << ',' << sc.real_filled << ',' << sc.model_filled << ',' << sc.both << ','
            << sc.false_fill << ',' << sc.missed << ',' << sc.real_qty << ',' << sc.model_qty << ','
            << pct(0.5) << ',' << pct(0.1) << ',' << pct(0.9) << ',' << mabs << ','
            << (sc.ahead_n ? sc.ahead_abs / sc.ahead_n : std::nan("")) << ','
            << (sc.ahead_n ? sc.ahead_err / sc.ahead_n : std::nan("")) << ',' << sc.ahead_n << '\n';
    }
    return 0;
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 2) { std::cerr << "usage: l3_replay validate|shadow|quote ...\n"; return 2; }
    std::string mode = argv[1];
    try {
        if (mode == "validate") return validate(argc, argv);
        if (mode == "cancelpos") return cancelpos(argc, argv);
        if (mode == "shadow") return shadow(argc, argv);
        if (mode == "quote") return quote_main(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << '\n';
        return 1;
    }
    std::cerr << "unknown mode " << mode << '\n';
    return 2;
}
