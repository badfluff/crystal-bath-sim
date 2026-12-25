// Values over time: the target, the surroundings, and the delayed heater power.
// The counterparts of core/setpoint.py and core/signals.py.
#pragma once

#include <algorithm>
#include <cstddef>
#include <stdexcept>
#include <vector>

namespace bathsim {

// Times closer than this (seconds) count as the same instant.
constexpr double kTol = 1e-9;

// Index of the last entry of `times` that is <= t, or -1 if there is none.
inline std::ptrdiff_t last_at_or_before(const std::vector<double>& times, double t) {
    return std::upper_bound(times.begin(), times.end(), t) - times.begin() - 1;
}

// The target as straight pieces in time order.
struct PieceTable {
    std::vector<double> t_start_s, T_start_C, rate_C_per_h;

    double value(double t) const {
        const auto i = static_cast<std::size_t>(std::max<std::ptrdiff_t>(find(t), 0));
        return T_start_C[i] + rate_C_per_h[i] * std::max(t - t_start_s[i], 0.0) / 3600.0;
    }
    double rate(double t) const {
        const std::ptrdiff_t i = find(t);
        return i >= 0 ? rate_C_per_h[static_cast<std::size_t>(i)] : 0.0;
    }

private:
    std::ptrdiff_t find(double t) const { return last_at_or_before(t_start_s, t); }
};

// Conditions around the bath at one instant.
struct Env {
    double T_room = 20;
    bool stirrer_on = true;
};

// Conditions that hold from each of `times` until the next. `before` applies ahead of the first.
struct EnvSignal {
    Env before;
    std::vector<double> times;
    std::vector<Env> values;

    const Env& at(double t) const {
        const std::ptrdiff_t i = last_at_or_before(times, t);
        return i < 0 ? before : values[static_cast<std::size_t>(i)];
    }
    // Adds the change times strictly inside (t0, t1) to `out`.
    void add_changes(double t0, double t1, std::vector<double>& out) const {
        auto it = std::upper_bound(times.begin(), times.end(), t0);
        for (; it != times.end() && *it < t1; ++it) out.push_back(*it);
    }
};

// Delays the heater power by a fixed time, as the model asks.
class DelayLine {
public:
    DelayLine(double delay_s, double u_before_W) : delay_(delay_s), u_before_(u_before_W) {}

    // Times must not go back. Pushing again at the same time replaces the last value.
    void push(double t, double watts) {
        if (!t_.empty() && t == t_.back()) {
            u_.back() = watts;
            return;
        }
        if (!t_.empty() && t < t_.back()) throw std::logic_error("heater power out of order");
        t_.push_back(t);
        u_.push_back(watts);
    }
    // Delayed power at time t.
    double at(double t) const {
        const std::ptrdiff_t i = last_at_or_before(t_, t - delay_);
        return i < 0 ? u_before_ : u_[static_cast<std::size_t>(i)];
    }
    // Adds the times strictly inside (t0, t1) where the delayed power changes to `out`.
    void add_changes(double t0, double t1, std::vector<double>& out) const {
        for (double pushed : t_) {
            const double t = pushed + delay_;
            if (t >= t1) break;
            if (t > t0) out.push_back(t);
        }
    }
    // Forgets what can no longer matter from time t on.
    void prune(double t) {
        const std::ptrdiff_t n = last_at_or_before(t_, t - delay_);
        if (n > 0) {
            t_.erase(t_.begin(), t_.begin() + n);
            u_.erase(u_.begin(), u_.begin() + n);
        }
    }

private:
    double delay_, u_before_;
    std::vector<double> t_, u_;  // short: only what is still on its way
};

}  // namespace bathsim
