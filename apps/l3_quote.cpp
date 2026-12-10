// Quoting experiments on the MBO replay: `l3_replay quote key=value ...`.
//
// Two clocks. The exchange orders events by ts_event. The strategy sees an event at its
// Databento capture time ts_recv plus feed_ns (once per packet: records sharing a ts_recv are
// seen together), decides at once, and its order or cancel reaches
// the exchange entry_ns (cancel_ns) later, where it is inserted before the first record with a
// ts_event at or after that time. A fill notice reaches the strategy fill_ns after the capture time
// of the record that produced the fill. The window-end close walks the displayed book.
//
// loop=open   one strategy whose quotes do not depend on fills; every model gets the same
//             orders and cancels at the same times, so models differ only in how they fill.
//             Fills are scored against the L3 model (false fills, missed fills, timing) and the
//             queue-ahead estimates against L3's at every print at the order's price.
// loop=closed one strategy per model; each strategy's inventory and quotes follow its own
//             model's fills.
//
// Accounting per model (ticks): cash and position from exchange-time fills, equity marked at
// the mid once a second for drawdown and inventory, markouts of every fill at 100 ms, 1 s, 5 s
// and 30 s, and at the window end every order is cancelled and the position is closed at the
// touch (liquidation cost = half spread per contract). Fees are applied afterwards per scenario.
//
// Keys: mbo tick w0 w1 cdf loop models family h skew micro toxic sticky size maxpos
//       feed_ns entry_ns cancel_ns fill_ns out [fills_out]
//       [events_out ev_t0 ev_t1 symbol fee_usd]: one row per exchange event (ts_event in
//       [ev_t0, ev_t1)) and model, with the record that ended the event, the top five levels,
//       the strategy's live quotes as that model sees them (queue ahead and behind, rank, join
//       time, size left) and the model's inventory, cash and P&L. For the replay notebooks.

#include "../market_data/MboFile.hpp"
#include "../orderbook/L3Book.hpp"
#include "../simulator/QueueModels.hpp"
#include "../strategy/Quoter.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <memory>
#include <queue>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace lmm {

namespace {

constexpr Timestamp kHorizons[4] = {100'000'000, 1'000'000'000, 5'000'000'000, 30'000'000'000};
constexpr const char* kHorizonNames[4] = {"100ms", "1s", "5s", "30s"};
constexpr std::int64_t kNone = INT64_MIN;

std::unique_ptr<ExecModel> make_model(const std::string& n, const std::string& cdf) {
    if (n == "touch") return std::make_unique<L1Model>(L1Rule::Touch);
    if (n == "through") return std::make_unique<L1Model>(L1Rule::Through);
    if (n == "queue-behind") return std::make_unique<L1Model>(L1Rule::QueueBehind);
    if (n == "queue-proportional") return std::make_unique<L1Model>(L1Rule::QueueProportional);
    if (n == "l2-uniform") return std::make_unique<L2ProbModel>(CancelCdf{});
    if (n == "l2-prob") return std::make_unique<L2ProbModel>(CancelCdf::load(cdf));
    if (n.rfind("l2-age:", 0) == 0) return std::make_unique<L2ProbModel>(CancelCdf{}, std::stod(n.substr(7)));
    if (n == "l3") return std::make_unique<L3Model>();
    throw std::runtime_error("unknown model " + n);
}

struct FillRec {
    Timestamp ts; Side side; Price px; Qty qty; std::int64_t mid2; std::int64_t mo[4]; char reason;
};

struct Acct {
    Qty pos = 0, contracts = 0, liq_contracts = 0;
    double cash = 0, liq_cost = 0, pnl_mid_end = 0;
    std::uint64_t fills = 0, buys = 0, sells = 0;
    std::vector<FillRec> f;
    double peak = 0, mdd = 0; bool seeded = false;
    double inv_abs = 0; std::uint64_t inv_n = 0; Qty inv_max = 0;
    std::unordered_map<OrderId, std::pair<Qty, Timestamp>> by_order;   // filled qty, first fill
    double ahead_abs = 0, ahead_err = 0; std::uint64_t ahead_n = 0;
};

struct LiveOrder { OrderId id = 0; Price px = 0; Qty leaves = 0; bool live = false; Timestamp t_join = 0; };

struct Strat {
    Qty pos = 0;
    LiveOrder bid, ask;
    std::uint64_t orders = 0, cancels = 0;
};

struct Act {
    Timestamp t; std::uint64_t seq; int model; bool cancel; SimOrder o;
    bool operator>(const Act& b) const { return t != b.t ? t > b.t : seq > b.seq; }
};

struct Note {
    Timestamp t; std::uint64_t seq; int strat; SimFill f;
    bool operator>(const Note& b) const { return t != b.t ? t > b.t : seq > b.seq; }
};

struct Mark {
    Timestamp t; int model; std::size_t fill; int h;
    bool operator>(const Mark& b) const { return t > b.t; }
};

std::map<std::string, std::string> parse(int argc, char** argv) {
    std::map<std::string, std::string> kv;
    for (int i = 2; i < argc; ++i) {
        std::string a = argv[i];
        auto eq = a.find('=');
        if (eq == std::string::npos) throw std::runtime_error("expected key=value: " + a);
        kv[a.substr(0, eq)] = a.substr(eq + 1);
    }
    return kv;
}

} // namespace

int quote_main(int argc, char** argv) {
    auto kv = parse(argc, argv);
    auto get = [&](const std::string& k, const std::string& d = "") {
        auto it = kv.find(k);
        if (it != kv.end()) return it->second;
        if (d.empty()) throw std::runtime_error("missing " + k);
        return d;
    };
    const auto w0 = static_cast<std::uint64_t>(std::stoull(get("w0"))), w1 = static_cast<std::uint64_t>(std::stoull(get("w1")));
    const bool open = get("loop", "open") == "open";
    QuoteParams qp;
    qp.family = get("family", "fixed");
    qp.half_spread = std::stod(get("h", "0.5"));
    qp.inv_skew = std::stod(get("skew", "0"));
    qp.micro_weight = std::stod(get("micro", "0"));
    qp.toxic = std::stod(get("toxic", "0"));
    qp.sticky = std::stoll(get("sticky", "-1"));
    qp.size = std::stoll(get("size", "1"));
    qp.max_pos = std::stoll(get("maxpos", "10"));
    const Timestamp feed_ns = std::stoll(get("feed_ns", "0")), entry_ns = std::stoll(get("entry_ns", "100000")),
                    cancel_ns = std::stoll(get("cancel_ns", get("entry_ns", "100000"))),
                    fill_ns = std::stoll(get("fill_ns", "100000"));

    std::vector<std::string> names;
    {
        std::string m = get("models", "touch,through,queue-behind,queue-proportional,l2-uniform,l2-prob,l3");
        std::stringstream ss(m);
        for (std::string x; std::getline(ss, x, ',');) names.push_back(x);
    }
    const std::string cdf = get("cdf", "-");
    std::vector<std::unique_ptr<ExecModel>> models;
    for (auto& n : names) models.push_back(make_model(n, cdf));
    const int M = static_cast<int>(models.size());
    int l3 = -1;
    for (int k = 0; k < M; ++k) if (names[k] == "l3") l3 = k;

    auto recs = load_mbo(get("mbo"));
    L3Book book(std::stoll(get("tick")));
    std::vector<Acct> acct(M);
    std::vector<Strat> strat(open ? 1 : M);
    std::vector<OrderId> submitted;
    std::unordered_map<OrderId, Side> order_side;
    std::priority_queue<Act, std::vector<Act>, std::greater<>> acts;
    std::priority_queue<Note, std::vector<Note>, std::greater<>> notes;
    std::priority_queue<Mark, std::vector<Mark>, std::greater<>> marks;
    std::uint64_t seq = 0;
    OrderId next_id = 1;
    bool ended = false;
    Timestamp next_sample = 0;

    auto mid2 = [&]() -> std::int64_t {
        return book.has_bid() && book.has_ask() ? book.best_bid() + book.best_ask() : kNone;
    };
    auto send = [&](int s, Side side, Price px, Timestamp now) {
        SimOrder o{next_id++, side, px, qp.size};
        acts.push(Act{now + entry_ns, seq++, open ? -1 : s, false, o});
        auto& lo = side == Side::Buy ? strat[s].bid : strat[s].ask;
        lo = LiveOrder{o.id, px, qp.size, true, now + entry_ns};
        ++strat[s].orders;
        submitted.push_back(o.id);
        order_side[o.id] = side;
    };
    auto pull = [&](int s, LiveOrder& lo, Timestamp now) {
        if (!lo.live) return;
        acts.push(Act{now + cancel_ns, seq++, open ? -1 : s, true, SimOrder{lo.id, Side::Buy, 0, 0}});
        lo.live = false;
        ++strat[s].cancels;
    };
    auto ahead_for = [&](int s, OrderId id) -> std::optional<Qty> {
        int k = open ? l3 : s;
        return k < 0 ? std::nullopt : models[k]->ahead(id, book);
    };
    auto decide = [&](int s, const BookView& v, Timestamp now) {
        Strat& st = strat[s];
        Target t = quote_target(qp, v, open ? 0 : st.pos);
        for (int b = 0; b < 2; ++b) {
            bool on = b == 0 ? t.bid_on : t.ask_on;
            Price tp = b == 0 ? t.bid : t.ask;
            LiveOrder& lo = b == 0 ? st.bid : st.ask;
            Side side = b == 0 ? Side::Buy : Side::Sell;
            if (!on) { pull(s, lo, now); continue; }
            if (lo.live && lo.px == tp) continue;
            if (lo.live && qp.sticky >= 0 && std::llabs(lo.px - tp) == 1) {
                bool valid = side == Side::Buy ? lo.px < v.ask : lo.px > v.bid;
                auto a = ahead_for(s, lo.id);
                if (valid && a && *a <= qp.sticky) continue;
            }
            pull(s, lo, now);
            send(s, side, tp, now);
        }
    };
    auto end_session = [&]() {
        for (int k = 0; k < M; ++k) {
            for (OrderId id : submitted) models[k]->cancel(id);
            models[k]->fills.clear();
            auto& a = acct[k];
            std::int64_t m2 = mid2();
            if (m2 == kNone) continue;
            a.pnl_mid_end = a.cash + static_cast<double>(a.pos) * m2 / 2.0;
            // Close the position against the displayed book, level by level (no latency).
            Qty left = std::llabs(a.pos);
            Side hit = a.pos > 0 ? Side::Buy : Side::Sell;   // a long position sells into the bids
            Price last_px = 0;
            for (auto [px, sz] : book.top(hit, 50)) {
                if (left == 0) break;
                Qty q = std::min(left, sz);
                double signed_q = a.pos > 0 ? static_cast<double>(q) : -static_cast<double>(q);
                a.cash += signed_q * static_cast<double>(px);
                a.liq_cost += static_cast<double>(q) * std::abs(m2 / 2.0 - static_cast<double>(px));
                left -= q;
                last_px = px;
            }
            if (left > 0) {   // deeper than the levels read: the rest at the last price seen
                double signed_q = a.pos > 0 ? static_cast<double>(left) : -static_cast<double>(left);
                a.cash += signed_q * static_cast<double>(last_px);
                a.liq_cost += static_cast<double>(left) * std::abs(m2 / 2.0 - static_cast<double>(last_px));
            }
            a.liq_contracts = std::llabs(a.pos);
            a.contracts += a.liq_contracts;
            a.pos = 0;
        }
        while (!acts.empty()) acts.pop();
    };

    std::ofstream ev;
    Timestamp ev0 = 0, ev1 = 0;
    const double fee_usd = std::stod(get("fee_usd", "0.351"));
    const double tick_usd = std::stod(get("tick_usd", "6.25"));
    const std::string symbol = get("symbol", "?");
    if (kv.count("events_out")) {
        ev.open(kv["events_out"]);
        ev << std::setprecision(15);
        ev0 = std::stoll(get("ev_t0")); ev1 = std::stoll(get("ev_t1"));
        ev << "instrument,ts_ns,ts_recv,mbo_sequence,mbo_action,mbo_side,mbo_order_id,mbo_px,mbo_size,mid";
        for (const char* sd : {"bid", "ask"})
            for (int i = 1; i <= 5; ++i) ev << ',' << sd << i << "_px," << sd << i << "_sz," << sd << i << "_n";
        ev << ",model";
        for (const char* sd : {"qbid", "qask"})
            ev << ',' << sd << "_id," << sd << "_px," << sd << "_left," << sd << "_ahead," << sd << "_behind," << sd << "_rank," << sd << "_joined_ns";
        ev << ",inventory,cash_ticks,gross_pnl_usd,contracts,fees_usd,net_pnl_usd\n";
    }
    auto write_events = [&](const MboRec& r) {
        std::int64_t m2 = mid2();
        auto bids = book.depth(Side::Buy, 5), asks = book.depth(Side::Sell, 5);
        for (int k = 0; k < M; ++k) {
            ev << symbol << ',' << r.ts_event << ',' << r.ts_recv << ',' << r.sequence << ',' << r.action << ',' << r.side << ',' << r.order_id << ','
               << (r.price == kUndefPrice ? std::string() : std::to_string(book.to_ticks(r.price))) << ',' << r.size << ','
               << (m2 == kNone ? std::string() : std::to_string(m2 / 2.0));
            for (auto* lv : {&bids, &asks})
                for (std::size_t i = 0; i < 5; ++i) {
                    if (i < lv->size()) ev << ',' << std::get<0>((*lv)[i]) << ',' << std::get<1>((*lv)[i]) << ',' << std::get<2>((*lv)[i]);
                    else ev << ",,,";
                }
            ev << ',' << names[k];
            const Strat& st = strat[open ? 0 : k];
            for (const LiveOrder* lo : {&st.bid, &st.ask}) {
                if (!models[k]->live(lo->id)) { ev << ",,,,,,,"; continue; }
                Side sd = lo == &st.bid ? Side::Buy : Side::Sell;
                auto a = models[k]->ahead(lo->id, book);
                auto it = acct[k].by_order.find(lo->id);
                Qty left = qp.size - (it == acct[k].by_order.end() ? 0 : it->second.first);
                std::string behind, rank;
                if (names[k] == "l3") {
                    auto key = static_cast<L3Model*>(models[k].get())->key(lo->id);
                    behind = std::to_string(book.behind_of(sd, lo->px, key));
                    rank = std::to_string(book.orders_ahead(sd, lo->px, key));
                } else if (a) {
                    behind = std::to_string(std::max<Qty>(0, book.level_total(sd, lo->px) - *a));
                }
                ev << ',' << lo->id << ',' << lo->px << ',' << left << ',' << (a ? std::to_string(*a) : std::string()) << ','
                   << behind << ',' << rank << ',' << lo->t_join;
            }
            const auto& a = acct[k];
            double gross = m2 == kNone ? std::nan("") : (a.cash + static_cast<double>(a.pos) * m2 / 2.0) * tick_usd;
            double fees = fee_usd * static_cast<double>(a.contracts);
            ev << ',' << a.pos << ',' << a.cash << ',' << gross << ',' << a.contracts << ',' << fees << ',' << gross - fees << '\n';
        }
    };

    for (std::size_t i = 0; i < recs.size(); ++i) {
        const auto& r = recs[i];
        // Records captured in one packet share ts_recv; the strategy sees the packet at once.
        const bool packet_end = i + 1 == recs.size() || recs[i + 1].ts_recv != r.ts_recv;
        const auto te = static_cast<Timestamp>(r.ts_event);
        if (!ended && r.ts_recv >= w1) { end_session(); ended = true; }
        while (!acts.empty() && acts.top().t <= te) {
            Act a = acts.top(); acts.pop();
            for (int k = 0; k < M; ++k) {
                if (a.model >= 0 && a.model != k) continue;
                if (a.cancel) models[k]->cancel(a.o.id);
                else models[k]->submit(a.o, a.t, book);
            }
        }
        while (!marks.empty() && marks.top().t <= te) {
            Mark m = marks.top(); marks.pop();
            acct[m.model].f[m.fill].mo[m.h] = mid2();
        }
        // Queue-ahead error at prints at a live order's price, before the models see the print.
        if (open && l3 >= 0 && !ended && r.action == 'T' && (r.side == 'A' || r.side == 'B') && r.price != kUndefPrice) {
            Side passive = r.side == 'B' ? Side::Sell : Side::Buy;
            const LiveOrder& lo = passive == Side::Buy ? strat[0].bid : strat[0].ask;
            if (lo.live && lo.px == book.to_ticks(r.price)) {
                auto truth = models[l3]->ahead(lo.id, book);
                for (int k = 0; truth && k < M; ++k) {
                    auto e = models[k]->ahead(lo.id, book);
                    if (!e) continue;
                    double d = static_cast<double>(*e - *truth);
                    acct[k].ahead_abs += std::abs(d); acct[k].ahead_err += d; ++acct[k].ahead_n;
                }
            }
        }
        const L3Order* filled = book.apply(r);
        for (int k = 0; k < M; ++k) {
            models[k]->on_record(r, book, filled);
            for (const auto& f : models[k]->fills) {
                auto& a = acct[k];
                Side side = order_side.at(f.id);
                Qty sq = side == Side::Buy ? f.qty : -f.qty;
                a.pos += sq;
                a.cash -= static_cast<double>(sq * f.px);
                a.contracts += f.qty;
                ++a.fills;
                (side == Side::Buy ? a.buys : a.sells) += f.qty;
                auto& bo = a.by_order[f.id];
                if (bo.first == 0) bo.second = f.ts;
                bo.first += f.qty;
                a.f.push_back(FillRec{f.ts, side, f.px, f.qty, mid2(), {kNone, kNone, kNone, kNone}, f.reason});
                for (int h = 0; h < 4; ++h) marks.push(Mark{f.ts + kHorizons[h], k, a.f.size() - 1, h});
                a.inv_max = std::max<Qty>(a.inv_max, a.pos < 0 ? -a.pos : a.pos);
                // The fill notice reaches the strategy fill_ns after the capture time of the
                // record that produced it: the same clock as the market data it sees.
                if (!open) notes.push(Note{static_cast<Timestamp>(r.ts_recv) + fill_ns, seq++, k, f});
            }
            models[k]->fills.clear();
        }
        if (ev.is_open() && (r.flags & kFlagLast) && te >= ev0 && te < ev1) write_events(r);
        if (ended) continue;
        const Timestamp now = static_cast<Timestamp>(r.ts_recv) + feed_ns;
        while (!notes.empty() && notes.top().t <= now) {
            Note n = notes.top(); notes.pop();
            Strat& st = strat[n.strat];
            Side side = order_side.at(n.f.id);
            st.pos += side == Side::Buy ? n.f.qty : -n.f.qty;
            for (LiveOrder* lo : {&st.bid, &st.ask})
                if (lo->live && lo->id == n.f.id && (lo->leaves -= n.f.qty) <= 0) lo->live = false;
        }
        if (r.ts_recv < w0 || !(r.flags & kFlagLast) || !packet_end || !book.has_bid() || !book.has_ask()) continue;
        if (book.best_bid() >= book.best_ask()) continue;
        BookView v{book.best_bid(), book.best_ask(), book.level_total(Side::Buy, book.best_bid()),
                   book.level_total(Side::Sell, book.best_ask())};
        for (int s = 0; s < static_cast<int>(strat.size()); ++s) decide(s, v, now);
        if (te >= next_sample) {
            next_sample = te - te % 1'000'000'000 + 1'000'000'000;
            for (auto& a : acct) {
                double eq = a.cash + static_cast<double>(a.pos) * static_cast<double>(v.bid + v.ask) / 2.0;
                if (!a.seeded || eq > a.peak) { a.peak = eq; a.seeded = true; }
                a.mdd = std::max(a.mdd, a.peak - eq);
                a.inv_abs += static_cast<double>(std::llabs(a.pos)); ++a.inv_n;
            }
        }
    }
    if (!ended) end_session();

    // --- Output ---------------------------------------------------------------------------
    std::ofstream out(get("out"));
    out << std::setprecision(12);
    out << "model,loop,family,h,skew,micro,toxic,sticky,size,maxpos,feed_ns,entry_ns,cancel_ns,fill_ns,"
           "orders,cancels,fills,contracts,buys,sells,liq_contracts,pnl_mid_end_ticks,liq_cost_ticks,pnl_gross_ticks,"
           "max_drawdown_ticks,inv_mean_abs,inv_max_abs";
    for (auto h : kHorizonNames) out << ",markout_" << h << "_ticks";
    out << ",markout_n,orders_filled,vs_l3_false,vs_l3_missed,vs_l3_dt_us_median,ahead_mae,ahead_bias,ahead_n";
    const std::string reasons = "qctmpl";
    for (char c : reasons) out << ",n_" << c << ",markout_1s_" << c << "_ticks";
    out << '\n';
    for (int k = 0; k < M; ++k) {
        auto& a = acct[k];
        const Strat& st = strat[open ? 0 : k];
        double mo[4] = {0, 0, 0, 0}, w[4] = {0, 0, 0, 0};
        for (auto& f : a.f)
            for (int h = 0; h < 4; ++h) {
                if (f.mo[h] == kNone) continue;
                double d = (f.mo[h] / 2.0 - static_cast<double>(f.px)) * (f.side == Side::Buy ? 1 : -1);
                mo[h] += d * f.qty; w[h] += f.qty;
            }
        std::uint64_t fls = 0, mis = 0;
        std::vector<double> dts;
        if (open && l3 >= 0) {
            const auto& ref = acct[l3].by_order;
            for (auto& [id, q] : a.by_order) {
                auto it = ref.find(id);
                if (it == ref.end()) ++fls;
                else dts.push_back((q.second - it->second.second) / 1e3);
            }
            for (auto& [id, q] : ref) if (!a.by_order.count(id)) ++mis;
        }
        double dt_med = std::nan("");
        if (!dts.empty()) { std::nth_element(dts.begin(), dts.begin() + dts.size() / 2, dts.end()); dt_med = dts[dts.size() / 2]; }
        out << names[k] << ',' << (open ? "open" : "closed") << ',' << qp.family << ',' << qp.half_spread << ','
            << qp.inv_skew << ',' << qp.micro_weight << ',' << qp.toxic << ',' << qp.sticky << ',' << qp.size << ','
            << qp.max_pos << ',' << feed_ns << ',' << entry_ns << ',' << cancel_ns << ',' << fill_ns << ','
            << st.orders << ',' << st.cancels << ',' << a.fills << ',' << a.contracts << ',' << a.buys << ',' << a.sells << ','
            << a.liq_contracts << ',' << a.pnl_mid_end << ',' << a.liq_cost << ',' << a.cash << ',' << a.mdd << ','
            << (a.inv_n ? a.inv_abs / a.inv_n : 0.0) << ',' << a.inv_max;
        for (int h = 0; h < 4; ++h) out << ',' << (w[h] ? mo[h] / w[h] : std::nan(""));
        out << ',' << w[0] << ',' << a.by_order.size() << ',' << fls << ',' << mis << ',' << dt_med << ','
            << (a.ahead_n ? a.ahead_abs / a.ahead_n : std::nan("")) << ','
            << (a.ahead_n ? a.ahead_err / a.ahead_n : std::nan("")) << ',' << a.ahead_n;
        // 1 s markout by fill reason (spread at the fill included), contract-weighted.
        for (char c : reasons) {
            double m1 = 0, wt = 0;
            for (auto& fr : a.f) {
                if (fr.reason != c || fr.mo[1] == kNone) continue;
                m1 += (fr.mo[1] / 2.0 - static_cast<double>(fr.px)) * (fr.side == Side::Buy ? 1 : -1) * fr.qty;
                wt += fr.qty;
            }
            out << ',' << wt << ',' << (wt ? m1 / wt : std::nan(""));
        }
        out << '\n';
    }
    if (kv.count("fills_out")) {
        std::ofstream fo(kv["fills_out"]);
        fo << "model,ts_ns,side,px,qty,reason,mid2";
        for (auto h : kHorizonNames) fo << ",mid2_" << h;
        fo << '\n';
        for (int k = 0; k < M; ++k)
            for (auto& f : acct[k].f) {
                fo << names[k] << ',' << f.ts << ',' << (f.side == Side::Buy ? 'B' : 'S') << ',' << f.px << ',' << f.qty << ',' << f.reason << ',' << f.mid2;
                for (auto m : f.mo) { fo << ','; if (m != kNone) fo << m; }
                fo << '\n';
            }
    }
    return 0;
}

} // namespace lmm
