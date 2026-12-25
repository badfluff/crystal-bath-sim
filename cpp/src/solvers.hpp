// Fixed-step solvers: the counterparts of solvers/fixed_step.py.
#pragma once

#include <string>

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

// Throws std::invalid_argument for an unknown name.
SolverKind solver_kind(const std::string& name);

}  // namespace bathsim
