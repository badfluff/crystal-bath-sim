// The event loop: one closed-loop run from start to end.
//
// It jumps from event to event. When several fall at the same time, they run in this order:
//
// 1. Sample: the sensor looks at the probe temperature.
// 2. Ready: a finished reading reaches the controller's inbox.
// 3. Decide: the controller picks a duty, and the heater turns it into power until the next
//    decision.
// 4. Record: the state is stored for the result.
//
// The first decision happens when the first reading is ready, and PWM periods are counted from
// there. Until then the heater keeps the power it had before the run.
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "controller_library.hpp"
#include "heater.hpp"
#include "plant.hpp"
#include "sensor.hpp"
#include "signals.hpp"

namespace bathsim {

struct RunInput : PlantInput {
    double duty_before = 0;  // u_before_W as a duty, for the controller's reset
    SensorSettings sensor;
    std::vector<double> noise;  // see Sensor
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
