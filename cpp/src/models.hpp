// What every bath model provides, and the list of models.
#pragma once

#include <algorithm>
#include <array>
#include <memory>
#include <string>
#include <vector>

#include "blocks.hpp"
#include "signals.hpp"

namespace bathsim {

constexpr int kMaxStates = 4;
constexpr int kMaxOutputs = 6;

// Room for the largest model. Smaller models leave the rest at 0.
using State = std::array<double, kMaxStates>;
using Names = std::vector<std::string>;

class Model {
public:
    virtual ~Model() = default;
    virtual const Names& state_names() const = 0;
    int n_states() const { return static_cast<int>(state_names().size()); }
    // Dead time between the heater and the model. The run loop applies it.
    virtual double input_delay_s() const { return 0.0; }
    // The state after a long time with the heater off.
    virtual State rest(double T_room) const {
        State x{};
        std::fill_n(x.begin(), state_names().size(), T_room);
        return x;
    }
    // How fast each state changes, per second. These are the model's equations.
    virtual State derivatives(const State& x, double u_W, const Env& env) const = 0;
    // The temperature the sensor sees.
    virtual double T_probe(const State& x, const Env& env) const = 0;
    // Values worth recording. "T_probe" comes first.
    virtual const Names& output_names() const = 0;
    // Writes one value per output name.
    virtual void outputs(const State& x, const Env& env, double* out) const = 0;
};

struct ModelInfo : BlockInfo {
    std::string family;             // "physics" or "data-driven"
    std::string default_param_set;  // file of saved values to start from, or "" for the defaults
    std::unique_ptr<Model> (*make)(ParamReader&) = nullptr;
};

// Shorthand for ModelInfo::make.
template <class M>
std::unique_ptr<Model> make_a(ParamReader& p) {
    return std::make_unique<M>(p);
}

const std::vector<ModelInfo>& models();

// Throws std::invalid_argument for an unknown name, and for missing or unknown parameters.
std::unique_ptr<Model> make_model(const std::string& name, const ParamMap& params);

}  // namespace bathsim
