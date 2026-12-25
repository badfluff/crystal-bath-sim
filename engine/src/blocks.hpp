// How the engine describes its own parts. Python reads these descriptions, so a model, sensor,
// heater or solver and its parameters are listed here in C++ and nowhere else.
#pragma once

#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "bathsim/controller.hpp"  // for Scale

namespace bathsim {

struct Param {
    std::string name;
    double value;  // default
    double min;
    double max;
    std::string unit;
    std::string doc;
    std::string source = "";  // where the default comes from
    Scale scale = Scale::linear;
    std::vector<std::string> choices = {};  // if not empty, the value is a position in this list
};

// A parameter that picks one of a few words. The first one is the default.
inline Param choice(std::string name, std::vector<std::string> choices, std::string doc) {
    const double last = static_cast<double>(choices.size()) - 1;
    return {std::move(name), 0, 0, last, "", std::move(doc), "", Scale::linear, std::move(choices)};
}

using ParamMap = std::map<std::string, double>;

struct Problem {
    std::string param, message;
};

struct BlockInfo {
    std::string name;
    std::string description;
    std::vector<Param> params;
    // Rules that involve more than one parameter. May be left out.
    std::vector<Problem> (*check)(const ParamMap&) = nullptr;
};

// Hands out parameters by name, and remembers which ones were asked for.
class ParamReader {
public:
    ParamReader(const std::string& block, const ParamMap& params)
        : block_(block), params_(params) {}

    double operator()(const std::string& name) {
        const auto it = params_.find(name);
        if (it == params_.end()) throw std::invalid_argument(block_ + ": missing parameter " + name);
        used_.insert(name);
        return it->second;
    }
    void check_all_used() const {
        for (const auto& [name, value] : params_) {
            if (!used_.count(name)) {
                throw std::invalid_argument(block_ + ": unknown parameter " + name);
            }
        }
    }

private:
    const std::string& block_;
    const ParamMap& params_;
    std::set<std::string> used_;
};

// The entry with this name in a list of descriptions.
template <class Info>
const Info& find_block(const std::vector<Info>& all, const std::string& name, const char* kind) {
    for (const Info& info : all) {
        if (info.name == name) return info;
    }
    throw std::invalid_argument(std::string("the engine has no ") + kind + " named " + name);
}

// Builds a block from its parameters, and complains about missing or unknown ones.
template <class Info>
auto make_block(const Info& info, const ParamMap& params) {
    ParamReader reader(info.name, params);
    auto block = info.make(reader);
    reader.check_all_used();
    return block;
}

}  // namespace bathsim
