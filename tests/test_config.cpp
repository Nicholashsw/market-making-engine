#include "catch.hpp"
#include "../core/Config.hpp"
#include "temp_file.hpp"

using namespace lmm;

TEST_CASE("config parses key = value and ignores comments and blank lines",
          "[config]") {
    TempFile f("# full line comment\n"
               "\n"
               "name = abc   # trailing comment\n"
               "  spaced   =   42  \n"
               "ratio=0.25\n"
               "flag_on = true\n"
               "flag_off = no\n"
               "no equals sign here\n"
               "empty =\n");
    Config c = Config::load(f.path);

    REQUIRE(c.get_str("name") == "abc");
    REQUIRE(c.get_int("spaced", 0) == 42);
    REQUIRE(c.get_double("ratio", 0.0) == Approx(0.25));
    REQUIRE(c.get_bool("flag_on", false));
    REQUIRE_FALSE(c.get_bool("flag_off", true));
    REQUIRE(c.has("empty"));
    REQUIRE(c.get_str("empty", "x") == "");
    REQUIRE_FALSE(c.has("no equals sign here"));
}

TEST_CASE("config returns the default for a missing key", "[config]") {
    TempFile f("a = 1\n");
    Config c = Config::load(f.path);

    REQUIRE_FALSE(c.has("b"));
    REQUIRE(c.get_str("b", "dflt") == "dflt");
    REQUIRE(c.get_int("b", 7) == 7);
    REQUIRE(c.get_double("b", 1.5) == 1.5);
    REQUIRE(c.get_bool("b", true));
}

TEST_CASE("config later duplicate key wins", "[config]") {
    TempFile f("a = 1\na = 2\n");
    REQUIRE(Config::load(f.path).get_int("a", 0) == 2);
}

TEST_CASE("config throws on a missing file and on a non-numeric value",
          "[config]") {
    REQUIRE_THROWS_AS(Config::load("/nonexistent/dir/none.ini"),
                      std::runtime_error);

    TempFile f("n = abc\n");
    Config c = Config::load(f.path);
    REQUIRE_THROWS(c.get_int("n", 0));
    REQUIRE_THROWS(c.get_double("n", 0.0));
}
