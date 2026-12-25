// Fixed-step solvers.
//
// Euler is first order: halving the step halves the error. It is here for comparison.
// RK4 is fourth order: halving the step cuts the error about 16 times. For a linear model it is
// stable for steps up to about 2.8 times the fastest time constant.
#pragma once

#include <vector>

#include "models.hpp"

namespace bathsim {

enum class SolverKind { euler, rk4 };

struct Solver {
    SolverKind kind = SolverKind::rk4;
    double max_step_s = 1.0;

    // State after `span` seconds with constant power and surroundings, in equal steps no longer
    // than max_step_s.
    State advance(const Model& model, State x, double u_W, const Env& env, double span) const;
};

struct SolverInfo : BlockInfo {
    Solver (*make)(ParamReader&) = nullptr;
};

const std::vector<SolverInfo>& solvers();

}  // namespace bathsim
