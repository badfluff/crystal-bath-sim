// The hot plate behind its solid-state relay: turns a duty (0 to 1) into watts over time.
#pragma once

#include <vector>

#include "blocks.hpp"

namespace bathsim {

struct HeaterSettings {
    bool switching = false;  // true: real on/off switching; false: spread evenly
    double P_rated_W = 0;
    double period_s = 1;
};

struct HeaterInfo : BlockInfo {
    HeaterSettings (*make)(ParamReader&) = nullptr;
};

const std::vector<HeaterInfo>& heaters();

struct PowerChange {
    double t, watts;
};

// Heater power on [t0, t1) for one duty. The first entry is at t0. PWM periods run from `origin`.
void heater_power(const HeaterSettings& h, double duty, double t0, double t1, double origin,
                  std::vector<PowerChange>& out);

}  // namespace bathsim
