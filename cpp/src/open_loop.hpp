// A run without a controller: the heater power is known from the start.
#pragma once

#include <vector>

#include "plant.hpp"

namespace bathsim {

struct OpenLoopInput : PlantInput {
    // The heater has power_W[i] from power_t_s[i] until the next. The first time must be 0.
    std::vector<double> power_t_s, power_W;
    std::vector<double> record_t_s;  // in time order
};

PlantRecord run_open_loop(const OpenLoopInput& in);

}  // namespace bathsim
