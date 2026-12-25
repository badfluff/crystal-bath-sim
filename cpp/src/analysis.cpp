#include "analysis.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>
#include <utility>

namespace bathsim {
namespace {

// How far each value is nudged to see its effect, in °C or W. Smaller loses digits to rounding,
// larger blurs the curves. Slopes come out right to about 9 digits.
constexpr double kNudge = 1e-3;

// Slope of f(d) at d = 0, where f gives a State or a double.
template <class F>
auto slope(const F& f) {
    auto up = f(kNudge);
    const auto down = f(-kNudge);
    if constexpr (std::is_same_v<decltype(up), double>) {
        return (up - down) / (2 * kNudge);
    } else {
        for (std::size_t i = 0; i < up.size(); ++i) up[i] = (up[i] - down[i]) / (2 * kNudge);
        return up;
    }
}

State nudged(State x, std::size_t i, double by) {
    x[i] += by;
    return x;
}

constexpr std::size_t kMaxUnknowns = kMaxStates + 1;
using Row = std::array<double, kMaxUnknowns + 1>;  // coefficients, then the right-hand side

// Solves n linear equations (Gauss elimination). The solution ends up in the last column.
void solve(std::array<Row, kMaxUnknowns>& rows, std::size_t n) {
    for (std::size_t col = 0; col < n; ++col) {
        std::size_t best = col;
        for (std::size_t r = col + 1; r < n; ++r) {
            if (std::fabs(rows[r][col]) > std::fabs(rows[best][col])) best = r;
        }
        std::swap(rows[col], rows[best]);
        const double pivot = rows[col][col];
        for (double& value : rows[col]) value /= pivot;
        for (std::size_t r = 0; r < n; ++r) {
            if (r == col) continue;
            const double factor = rows[r][col];
            for (std::size_t c = 0; c < rows[r].size(); ++c) rows[r][c] -= factor * rows[col][c];
        }
    }
}

}  // namespace

// Newton's method. The unknowns are the states and the heater power. The equations are "no state
// changes" and "the probe is at T_probe". Each round treats the model as a straight line around
// the last guess and jumps to where that line meets the target. Our models are nearly straight,
// so a few rounds are enough.
SteadyState steady_state(const Model& model, double T_probe, const Env& env) {
    const std::size_t n = model.state_names().size();
    SteadyState guess{model.rest(env.T_room), 0.0};
    for (int round = 0; round < 100; ++round) {
        std::array<Row, kMaxUnknowns> rows{};
        for (std::size_t j = 0; j < n; ++j) {
            const State dx = slope([&](double d) {
                return model.derivatives(nudged(guess.x, j, d), guess.u_W, env);
            });
            for (std::size_t i = 0; i < n; ++i) rows[i][j] = dx[i];
            rows[n][j] = slope([&](double d) { return model.T_probe(nudged(guess.x, j, d), env); });
        }
        const State du =
            slope([&](double d) { return model.derivatives(guess.x, guess.u_W + d, env); });
        const State now = model.derivatives(guess.x, guess.u_W, env);
        for (std::size_t i = 0; i < n; ++i) {
            rows[i][n] = du[i];
            rows[i][n + 1] = -now[i];
        }
        rows[n][n + 1] = T_probe - model.T_probe(guess.x, env);
        solve(rows, n + 1);

        double largest = std::fabs(rows[n][n + 1]);
        for (std::size_t i = 0; i < n; ++i) {
            guess.x[i] += rows[i][n + 1];
            largest = std::max(largest, std::fabs(rows[i][n + 1]));
        }
        guess.u_W += rows[n][n + 1];
        if (!std::isfinite(largest)) break;
        if (largest < 1e-9) return guess;
    }
    throw std::runtime_error("no steady state found");
}

Linearized linearize(const Model& model, const State& x, const Env& env) {
    const std::size_t n = model.state_names().size(), n_in = 2;
    Linearized out;
    out.A.resize(n * n);
    out.B.resize(n * n_in);
    out.C.resize(n);
    out.D.resize(n_in);
    for (std::size_t j = 0; j < n; ++j) {
        const State dx = slope([&](double d) { return model.derivatives(nudged(x, j, d), 0, env); });
        for (std::size_t i = 0; i < n; ++i) out.A[i * n + j] = dx[i];
        out.C[j] = slope([&](double d) { return model.T_probe(nudged(x, j, d), env); });
    }
    const auto room = [&](double d) {
        Env e = env;
        e.T_room += d;
        return e;
    };
    const State by_power = slope([&](double d) { return model.derivatives(x, d, env); });
    const State by_room = slope([&](double d) { return model.derivatives(x, 0, room(d)); });
    for (std::size_t i = 0; i < n; ++i) {
        out.B[i * n_in] = by_power[i];
        out.B[i * n_in + 1] = by_room[i];
    }
    out.D[1] = slope([&](double d) { return model.T_probe(x, room(d)); });
    return out;
}

}  // namespace bathsim
