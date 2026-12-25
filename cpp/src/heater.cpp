#include "heater.hpp"

#include <cmath>

#include "signals.hpp"

namespace bathsim {
namespace {

// Both kinds take the same numbers and deliver the same energy in every full period. They differ
// only in when it arrives.
std::vector<Param> params() {
    return {
        {"P_rated_W", 180, 1, 2000, "W", "Heater power when fully on", "SH-2 rating"},
        {"period_s", 2, 0.1, 600, "s", "PWM period; the controller picks one duty per period",
         "HEATER_PWM_PERIOD_MS in the firmware", Scale::log},
    };
}

HeaterInfo averaged() {
    HeaterInfo info;
    info.name = "averaged";
    info.description = "Steady power of duty × rated watts for the whole period (default)";
    info.params = params();
    info.make = [](ParamReader& p) -> HeaterSettings {
        return {false, p("P_rated_W"), p("period_s")};
    };
    return info;
}

HeaterInfo slow_pwm() {
    HeaterInfo info;
    info.name = "slow_pwm";
    info.description = "Real relay switching: fully on for duty × period, then off";
    info.params = params();
    info.make = [](ParamReader& p) -> HeaterSettings {
        return {true, p("P_rated_W"), p("period_s")};
    };
    return info;
}

}  // namespace

const std::vector<HeaterInfo>& heaters() {
    static const std::vector<HeaterInfo> all = {averaged(), slow_pwm()};
    return all;
}

void heater_power(const HeaterSettings& h, double duty, double t0, double t1, double origin,
                  std::vector<PowerChange>& out) {
    out.clear();
    if (!h.switching) {
        out.push_back({t0, duty * h.P_rated_W});
        return;
    }
    const auto change = [&](double t, double watts) {
        if (t >= t1 - kTol) return;
        if (t <= t0 + kTol) {
            out.assign(1, {t0, watts});  // already in force when the interval starts
        } else if (out.back().watts != watts) {
            out.push_back({t, watts});
        }
    };
    const auto period_index = [&](double t) {
        return static_cast<long>(std::floor((t - origin + kTol) / h.period_s));
    };
    const double on_s = duty * h.period_s;
    for (long k = period_index(t0), last = period_index(t1); k <= last; ++k) {
        const double start = origin + static_cast<double>(k) * h.period_s;
        change(start, on_s > 0 ? h.P_rated_W : 0.0);
        if (on_s < h.period_s) change(start + on_s, 0.0);
    }
}

}  // namespace bathsim
