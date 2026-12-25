// The bath models: the counterparts of bathsim/models/*.py, with the same names and equations.
#pragma once

#include <array>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "signals.hpp"

namespace bathsim {

constexpr int kMaxStates = 4;
constexpr int kMaxOutputs = 6;

// Room for the largest model. Smaller models leave the rest at 0.
using State = std::array<double, kMaxStates>;

class Model {
public:
    virtual ~Model() = default;
    virtual int n_states() const = 0;
    // Dead time between the heater and the model.
    virtual double input_delay_s() const { return 0.0; }
    virtual State derivatives(const State& x, double u_W, const Env& env) const = 0;
    // The temperature the sensor sees.
    virtual double T_probe(const State& x, const Env& env) const = 0;
    virtual const std::vector<std::string>& output_names() const = 0;
    // Writes one value per output name.
    virtual void outputs(const State& x, const Env& env, double* out) const = 0;
};

using ParamMap = std::map<std::string, double>;

// Throws std::invalid_argument for an unknown name, and for missing or left-over parameters.
std::unique_ptr<Model> make_model(const std::string& name, const ParamMap& params);

std::vector<std::string> model_names();

}  // namespace bathsim
