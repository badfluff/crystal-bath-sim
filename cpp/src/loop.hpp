// The event loop: one closed-loop run from start to end. The counterpart of `_python_loop` in
// core/closedloop.py, where the order of events is explained.
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "controller_library.hpp"
#include "plant.hpp"
#include "signals.hpp"

namespace bathsim {

struct SensorSettings {
    double sample_period_s = 0;
    double latency_s = 0;     // from taking a sample to having the reading
    double resolution_C = 0;  // 0 = no rounding
    double noise_std_C = 0;
    // Random numbers with standard deviation 1, one per sample, drawn by Python. That way both
    // engines get the same noise. May be empty if noise_std_C is 0.
    std::vector<double> noise;
};

struct HeaterSettings {
    bool switching = false;  // true: real on/off switching; false: spread evenly
    double P_rated_W = 0;
    double period_s = 0;
};

struct RunInput : PlantInput {
    double duty_before = 0;  // u_before_W as a duty, for the controller's reset
    SensorSettings sensor;
    HeaterSettings heater;
    PieceTable target;
    bool decide_every_reading = false;  // instead of once per PWM period
    double t_end_s = 0;
    double record_dt_s = 1;
    int n_records = 0;  // record k is at k·record_dt_s, but never after t_end_s
};

// Tables are stored row after row.
struct RunOutput {
    PlantRecord plant;
    std::vector<double> decisions;     // each: t, setpoint, measured, duty, duty_raw, telemetry...
    std::vector<double> readings;      // each: t_sample, t_ready, T_C
    std::vector<double> power;         // each: time, commanded watts from then on
    int n_decision_columns = 0;
};

// Called now and then with the simulated time. Throws to stop the run.
using Check = std::function<void(double t)>;

RunOutput run_loop(const RunInput& in, Controller& controller, const Check& check);

}  // namespace bathsim
