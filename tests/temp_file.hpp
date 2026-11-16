#pragma once

// Writes `content` to a unique file in the system temp directory and removes
// it when the object goes out of scope.

#include <atomic>
#include <filesystem>
#include <fstream>
#include <string>

struct TempFile {
    std::string path;

    explicit TempFile(const std::string& content) {
        static std::atomic<int> counter{0};
        path = (std::filesystem::temp_directory_path() /
                ("mm_test_" + std::to_string(counter++) + ".tmp")).string();
        std::ofstream(path) << content;
    }
    ~TempFile() { std::filesystem::remove(path); }
    TempFile(const TempFile&) = delete;
    TempFile& operator=(const TempFile&) = delete;
};
