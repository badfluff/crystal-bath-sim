#include "solvers.hpp"

#include <algorithm>
#include <cmath>

namespace bathsim {
namespace {

// x + h·k
State along(const State& x, double h, const State& k) {
    State out;
    for (std::size_t i = 0; i < out.size(); ++i) out[i] = x[i] + h * k[i];
    return out;
}

}  // namespace

State Solver::advance(const Model& model, State x, double u, const Env& env, double span) const {
    const int n = std::max(1, static_cast<int>(std::ceil(span / max_step_s * (1 - 1e-9))));
    const double h = span / n;
    const auto f = [&](const State& at) { return model.derivatives(at, u, env); };

    if (kind == SolverKind::euler) {
        for (int i = 0; i < n; ++i) x = along(x, h, f(x));
        return x;
    }
    for (int i = 0; i < n; ++i) {
        const State k1 = f(x);
        const State k2 = f(along(x, h / 2, k1));
        const State k3 = f(along(x, h / 2, k2));
        const State k4 = f(along(x, h, k3));
        State sum;
        for (std::size_t j = 0; j < sum.size(); ++j) {
            sum[j] = k1[j] + 2.0 * k2[j] + 2.0 * k3[j] + k4[j];
        }
        x = along(x, h / 6, sum);
    }
    return x;
}

const std::vector<SolverInfo>& solvers() {
    static const std::vector<SolverInfo> all = [] {
        SolverInfo euler, rk4;
        euler.name = "euler";
        euler.description = "Forward Euler, fixed step (first order; for comparison)";
        euler.make = [](ParamReader& p) -> Solver { return {SolverKind::euler, p("max_step_s")}; };
        rk4.name = "rk4";
        rk4.description = "Classic 4th-order Runge-Kutta, fixed step (default)";
        rk4.make = [](ParamReader& p) -> Solver { return {SolverKind::rk4, p("max_step_s")}; };
        euler.params = rk4.params = {
            {"max_step_s", 1, 1e-3, 600, "s", "Largest substep", "plan S1-D3", Scale::log},
        };
        return std::vector<SolverInfo>{euler, rk4};
    }();
    return all;
}

}  // namespace bathsim
