#pragma once

// Execution models for hypothetical orders replayed against a reconstructed MBO stream.
//
// All models see the same records in the same order and get the same orders at the same
// exchange times; they differ only in what they are allowed to know:
//
//   L1Model      the four original rules (touch, through, queue-behind, queue-proportional),
//                run unchanged through ExchangeSimulator on the top of book and trade prints
//                derived from the L3 book (same content as the L1 feed of tools/mbo_feed.py,
//                but stamped with exchange time ts_event instead of capture time ts_recv).
//   L2ProbModel  size at every price level plus trade prints, no order IDs. Queue ahead starts
//                at the size displayed at the order's price (any level, not only the best);
//                prints at the price consume it; a fall in size not explained by prints is a
//                cancellation, of which a share F(z) is taken to be ahead of the order, where
//                z = ahead / queue and F is the distribution of cancel positions measured from
//                L3 data on calibration days (F(z) = z is the old proportional rule).
//   L2 age       as L2ProbModel, but a cancellation is split by age instead of position: younger
//                orders cancel more, and everything behind the order joined after it, so a share
//                a / (a + rho * b) is taken to be ahead (a ahead, b behind). rho = 1 is the
//                proportional rule; rho -> infinity takes cancels from behind first (queue-behind).
//                rho is fitted on calibration days against L3 queue positions.
//   L3Model      the order gets a priority key in the reconstructed FIFO queue: everything
//                resting at its price when it arrives is ahead, everything added later behind.
//                It fills when a historical fill hits an order behind it at its price, when a
//                fill happens at a worse price on its side, or when an opposite order arrives
//                at a price that crosses it. Queue ahead is exact (cancels ahead are seen).
//
// No model lets the hypothetical order change history: the aggressor volume that filled it
// in the simulation also filled the historical orders behind it (no market impact). Hidden
// and implied liquidity are not in the MBO stream (docs/L3_VALIDATION.md).

#include "../core/Types.hpp"
#include "../market_data/MboFile.hpp"
#include "../orderbook/L3Book.hpp"
#include "ExchangeSimulator.hpp"
#include <memory>
#include <optional>
#include <unordered_map>
#include <string>
#include <vector>

namespace lmm {

struct SimOrder {
    OrderId   id;
    Side      side;
    Price     px;      // ticks
    Qty       qty;
};

struct SimFill {
    OrderId   id;
    Timestamp ts;      // exchange time of the fill
    Price     px;
    Qty       qty;
    char      reason = 'l';  // q: an order behind filled; t: fill at a worse price; c: crossing
                             // opposite order; m: marketable on arrival; p: print at our price
                             // used up the queue (L2); l: one of the original L1 rules
};

class ExecModel {
public:
    virtual ~ExecModel() = default;
    virtual const char* name() const = 0;
    // The order reaches the exchange at `ts`; `book` is the state after every record before it.
    virtual void submit(const SimOrder& o, Timestamp ts, L3Book& book) = 0;
    // Returns false if the order was no longer live (filled or unknown).
    virtual bool cancel(OrderId id) = 0;
    // After each record is applied to `book`; `filled` is the historical order an F refers to.
    virtual void on_record(const MboRec& r, const L3Book& book, const L3Order* filled) = 0;
    // The model's estimate of the size ahead of a live order (empty if it has none).
    virtual std::optional<Qty> ahead(OrderId id, const L3Book& book) const = 0;
    virtual bool live(OrderId id) const = 0;

    std::vector<SimFill> fills;   // appended by the model, drained by the caller
};

enum class L1Rule { Touch, Through, QueueBehind, QueueProportional };

class L1Model : public ExecModel {
public:
    explicit L1Model(L1Rule rule);
    const char* name() const override;
    void submit(const SimOrder& o, Timestamp ts, L3Book& book) override;
    bool cancel(OrderId id) override;
    void on_record(const MboRec& r, const L3Book& book, const L3Order* filled) override;
    std::optional<Qty> ahead(OrderId id, const L3Book& book) const override;
    bool live(OrderId id) const override;

private:
    L1Rule rule_;
    std::unique_ptr<ExchangeSimulator> sim_;
    TopOfBookEvent last_{};
    Timestamp now_ = 0;
};

// Cancel-position distribution: cdf[i] = share of cancelled size at the best that sat in the
// first (i+1)/n of the queue. Empty means uniform (F(z) = z).
struct CancelCdf {
    std::vector<double> cdf;
    double at(double z) const;
    static CancelCdf load(const std::string& csv_path);   // columns: z_hi,cdf
};

class L2ProbModel : public ExecModel {
public:
    explicit L2ProbModel(CancelCdf cdf, double rho = 0) : cdf_(std::move(cdf)), rho_(rho) {}
    const char* name() const override { return rho_ > 0 ? "l2-age" : "l2-prob"; }
    void submit(const SimOrder& o, Timestamp ts, L3Book& book) override;
    bool cancel(OrderId id) override;
    void on_record(const MboRec& r, const L3Book& book, const L3Order* filled) override;
    std::optional<Qty> ahead(OrderId id, const L3Book& book) const override;
    bool live(OrderId id) const override;

private:
    struct R { SimOrder o; Qty leaves; double ahead; Qty level; Qty printed; Timestamp ts; Qty cross_used = 0; };
    void fill(R& r, Qty q, Timestamp ts, char why);
    CancelCdf cdf_;
    double rho_;
    std::vector<R> rest_;
};

class L3Model : public ExecModel {
public:
    const char* name() const override { return "l3"; }
    void submit(const SimOrder& o, Timestamp ts, L3Book& book) override;
    // For shadow tests: the order takes a given priority key instead of a new one.
    void submit_with_key(const SimOrder& o, std::uint64_t key);
    bool cancel(OrderId id) override;
    void on_record(const MboRec& r, const L3Book& book, const L3Order* filled) override;
    std::optional<Qty> ahead(OrderId id, const L3Book& book) const override;
    bool live(OrderId id) const override;
    // Priority key of a live order (for queue rank and size behind); 0 if not live.
    std::uint64_t key(OrderId id) const;

private:
    struct R {
        SimOrder o; Qty leaves; std::uint64_t key;
        std::unordered_map<std::uint64_t, Qty> cross_used{};   // opposite order -> size already matched
    };
    void fill(R& r, Qty q, Timestamp ts, char why);
    std::vector<R> rest_;
};

// An order that crosses the opposite best on arrival takes liquidity: it walks the opposite levels
// at or better than its limit, filling at each level's price up to its displayed size. Returns the
// quantity filled; the rest rests.
Qty take_liquidity(const SimOrder& o, Timestamp ts, const L3Book& book, std::vector<SimFill>& out);

// Displayed size on the side opposite `s` at prices that cross or touch `px`.
Qty opposite_size_at_or_through(Side s, Price px, const L3Book& book);

} // namespace lmm
