cmake_minimum_required(VERSION 3.16)
project(market_making_engine CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release)
endif()

# Sensible warning level. Add -Wpedantic in CI if desired.
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    add_compile_options(-Wall -Wextra -Wshadow -Wno-unused-parameter)
endif()

# --- Engine library ---------------------------------------------------------
# Compiled into a single static lib consumed by both the runner and the
# test binary. Headers live alongside the sources.
add_library(mm_engine_core STATIC
    core/Events.cpp
    orderbook/OrderBook.cpp
    market_data/CsvFeedReader.cpp
    market_data/MboFile.cpp
    orderbook/L3Book.cpp
    simulator/QueueModels.cpp
    execution/OMS.cpp
    risk/RiskManager.cpp
    simulator/ExchangeSimulator.cpp
    strategy/MarketMaker.cpp
    backtest/BacktestDriver.cpp
)
target_include_directories(mm_engine_core PUBLIC ${CMAKE_SOURCE_DIR})

# --- Runner -----------------------------------------------------------------
add_executable(run_backtest apps/run_backtest.cpp)
target_link_libraries(run_backtest PRIVATE mm_engine_core)

# --- Order-level replay -----------------------------------------------------
add_executable(l3_replay apps/l3_replay.cpp apps/l3_quote.cpp)
target_link_libraries(l3_replay PRIVATE mm_engine_core)

# --- Tests ------------------------------------------------------------------
enable_testing()
add_executable(unit_tests
    tests/test_main.cpp
    tests/test_orderbook.cpp
    tests/test_oms.cpp
    tests/test_risk.cpp
    tests/test_simulator.cpp
    tests/test_strategy.cpp
    tests/test_event_bus.cpp
    tests/test_config.cpp
    tests/test_feed_reader.cpp
    tests/test_backtest.cpp
    tests/test_l3.cpp
)
target_include_directories(unit_tests PRIVATE third_party)
target_link_libraries(unit_tests PRIVATE mm_engine_core)
add_test(NAME unit_tests COMMAND unit_tests)
