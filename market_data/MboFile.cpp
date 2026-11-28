#include "MboFile.hpp"
#include <fstream>
#include <stdexcept>

namespace lmm {

std::vector<MboRec> load_mbo(const std::string& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in) throw std::runtime_error("cannot open " + path);
    auto bytes = static_cast<std::size_t>(in.tellg());
    if (bytes % sizeof(MboRec) != 0) throw std::runtime_error(path + ": not a whole number of records");
    std::vector<MboRec> out(bytes / sizeof(MboRec));
    in.seekg(0);
    in.read(reinterpret_cast<char*>(out.data()), static_cast<std::streamsize>(bytes));
    if (!in) throw std::runtime_error("short read " + path);
    return out;
}

} // namespace lmm
