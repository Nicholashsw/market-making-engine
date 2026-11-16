#include "catch.hpp"
#include "../market_data/CsvFeedReader.hpp"
#include "temp_file.hpp"

using namespace lmm;

TEST_CASE("feed reader reads rows and skips the header line", "[feed]") {
    TempFile f("ts_ns,symbol,bid_px,bid_sz,ask_px,ask_sz\n"
               "0,TEST,10000,100,10002,100\n"
               "1000,TEST,10001,90,10003,80\n"
               "2000,TEST,9999,70,10001,60\n");
    SymbolTable symbols;
    auto ev = CsvFeedReader::read(f.path, symbols);

    REQUIRE(ev.size() == 3);
    REQUIRE(symbols.name(ev[0].sym) == "TEST");
    REQUIRE(ev[0].ts == 0);
    REQUIRE(ev[0].bid_px == 10000);
    REQUIRE(ev[0].bid_sz == 100);
    REQUIRE(ev[0].ask_px == 10002);
    REQUIRE(ev[0].ask_sz == 100);
    REQUIRE(ev[1].ts == 1000);
    REQUIRE(ev[1].bid_sz == 90);
    REQUIRE(ev[1].ask_sz == 80);
    REQUIRE(ev[2].bid_px == 9999);
    REQUIRE(ev[2].ask_px == 10001);
}

TEST_CASE("feed reader treats the first line as a header whatever it says",
          "[feed]") {
    // No header check: a data row in line 1 is dropped.
    TempFile f("0,TEST,10000,100,10002,100\n"
               "1000,TEST,10001,90,10003,80\n");
    SymbolTable symbols;
    auto ev = CsvFeedReader::read(f.path, symbols);
    REQUIRE(ev.size() == 1);
    REQUIRE(ev[0].ts == 1000);
}

TEST_CASE("feed reader stable-sorts by timestamp and skips empty lines",
          "[feed]") {
    TempFile f("h\n"
               "2000,TEST,1,1,2,1\n"
               "\n"
               "1000,TEST,3,1,4,1\n"
               "1000,TEST,5,1,6,1\n");
    SymbolTable symbols;
    auto ev = CsvFeedReader::read(f.path, symbols);
    REQUIRE(ev.size() == 3);
    REQUIRE(ev[0].bid_px == 3);   // ties keep file order
    REQUIRE(ev[1].bid_px == 5);
    REQUIRE(ev[2].ts == 2000);
}

TEST_CASE("feed reader interns symbols to ids", "[feed]") {
    TempFile f("h\n"
               "0,AAA,1,1,2,1\n"
               "1,BBB,1,1,2,1\n"
               "2,AAA,1,1,2,1\n");
    SymbolTable symbols;
    auto ev = CsvFeedReader::read(f.path, symbols);
    REQUIRE(ev[0].sym == ev[2].sym);
    REQUIRE(ev[0].sym != ev[1].sym);
    REQUIRE(symbols.name(ev[1].sym) == "BBB");
}

TEST_CASE("feed reader throws on missing file, empty file and bad rows",
          "[feed]") {
    SymbolTable symbols;
    REQUIRE_THROWS_AS(CsvFeedReader::read("/nonexistent/none.csv", symbols),
                      std::runtime_error);

    TempFile empty("");
    REQUIRE_THROWS_AS(CsvFeedReader::read(empty.path, symbols),
                      std::runtime_error);

    TempFile few("h\n0,TEST,1,1\n");
    REQUIRE_THROWS_AS(CsvFeedReader::read(few.path, symbols),
                      std::runtime_error);

    TempFile bad("h\n0,TEST,x,1,2,1\n");
    REQUIRE_THROWS_AS(CsvFeedReader::read(bad.path, symbols),
                      std::runtime_error);
}

TEST_CASE("feed reader reads trade prints", "[feed]") {
    TempFile f("ts_ns,symbol,side,px,sz\n"
               "2000,TEST,S,10000,7\n"
               "1000,TEST,B,10002,3\n");
    SymbolTable symbols;
    auto tr = CsvFeedReader::read_trades(f.path, symbols);

    REQUIRE(tr.size() == 2);
    REQUIRE(tr[0].ts == 1000);
    REQUIRE(tr[0].aggressor == Side::Buy);
    REQUIRE(tr[0].px == 10002);
    REQUIRE(tr[0].sz == 3);
    REQUIRE(tr[1].aggressor == Side::Sell);
}

TEST_CASE("feed reader rejects a trade row with an unknown side", "[feed]") {
    TempFile f("ts_ns,symbol,side,px,sz\n"
               "1000,TEST,X,10002,3\n");
    SymbolTable symbols;
    REQUIRE_THROWS_AS(CsvFeedReader::read_trades(f.path, symbols),
                      std::runtime_error);
}
