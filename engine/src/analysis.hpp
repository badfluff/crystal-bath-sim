// Questions about a model that need no run. They work for every model, using only its equations.
#pragma once

#include <vector>

#include "models.hpp"

namespace bathsim {

struct SteadyState {
    State x{};
    double u_W = 0;  // the heater power that holds it
};

// The state in which the probe stays at T_probe. Throws std::runtime_error if none is found.
SteadyState steady_state(const Model& model, double T_probe, const Env& env);

// Small changes around a state x follow dx/dt = A·x + B·v and T_probe = C·x + D·v, where v is
// (heater power, room temperature). Dead time is not included. Tables are stored row after row.
struct Linearized {
    std::vector<double> A, B, C, D;
};

Linearized linearize(const Model& model, const State& x, const Env& env);

}  // namespace bathsim
