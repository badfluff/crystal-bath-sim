#include "loop.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <deque>
#include <limits>
#include <stdexcept>

namespace bathsim {
namespace {

constexpr double kInf = std::numeric_limits<double>::infinity();
// `check` may call Python, which then has to wait for its other threads. So the run looks at the
// clock now and then, and only calls `check` after this much real time.
constexpr long kEventsPerLook = 2000;
constexpr std::chrono::milliseconds kCheckEvery{20};

[[noreturn]] void fail_bad_duty(const std::string& controller, double raw, double t) {
    char text[80];
    std::snprintf(text, sizeof text, " returned %g at t = %g s", raw, t);
    throw std::invalid_argument(controller + text);
}

}  // namespace

RunOutput run_loop(const RunInput& in, Controller& controller, const Check& check) {
    Plant plant(in);
    const Sensor sensor(in.sensor, in.noise);
    const int n_telemetry = controller.n_telemetry();

    RunOutput out;
    out.n_decision_columns = 5 + n_telemetry;
    out.plant.reserve(plant.model(), in.record_t_s.size());
    out.power = {0.0, in.u_before_W};

    controller.reset(in.duty_before);
    const double origin = sensor.ready_time(0);  // first decision; PWM periods start here
    std::deque<Reading> converting;              // sampled, not ready yet
    std::vector<Reading> inbox;                  // ready, not yet seen by a decision
    Reading newest{};
    std::vector<PowerChange> changes;
    std::vector<double> telemetry(static_cast<std::size_t>(n_telemetry));
    double t_previous = 0;

    const auto decide = [&](long k, double t) {
        double dt, t_next;
        if (in.decide_every_reading) {
            dt = k > 0 ? t - t_previous : 0.0;
            t_next = sensor.ready_time(k + 1);
        } else {
            dt = in.heater.period_s;
            t_next = origin + static_cast<double>(k + 1) * in.heater.period_s;
        }
        t_previous = t;
        Context ctx;
        ctx.t = t;
        ctx.dt = dt;
        ctx.setpoint = in.target.value(t);
        ctx.measured = newest.T_C;
        ctx.setpoint_rate = in.target.rate(t);
        ctx.readings = Readings(inbox.data(), static_cast<std::int32_t>(inbox.size()));
        ctx.setpoint_data = &in.target;
        ctx.setpoint_fn = [](const void* table, double time) {
            return static_cast<const PieceTable*>(table)->value(time);
        };
        const double raw = controller.update(ctx);
        inbox.clear();
        if (!std::isfinite(raw)) fail_bad_duty(controller.name(), raw, t);
        const double duty = std::min(std::max(raw, 0.0), 1.0);
        heater_power(in.heater, duty, t, t_next, origin, changes);
        for (const PowerChange& c : changes) {
            plant.set_power(c.t, c.watts);
            out.power.insert(out.power.end(), {c.t, c.watts});
        }
        out.decisions.insert(out.decisions.end(), {t, ctx.setpoint, ctx.measured, duty, raw});
        controller.telemetry(telemetry.data());
        out.decisions.insert(out.decisions.end(), telemetry.begin(), telemetry.end());
    };

    long k_sample = 0, k_decide = 0;
    std::size_t k_record = 0;
    double t_decide = origin;
    // Only a sample and a recording look at the bath. A finished reading and a decision don't, and
    // a change of power is a step boundary of its own, so neither needs a solver step. Euler still
    // stops at every event, because its error depends on the length of its steps.
    const bool stop_at_every_event = in.solver.kind == SolverKind::euler;
    using Clock = std::chrono::steady_clock;
    Clock::time_point next_check = Clock::now();
    for (long n_events = 0; k_record < in.record_t_s.size(); ++n_events) {
        if (n_events % kEventsPerLook == 0 && Clock::now() >= next_check) {
            check(plant.time());
            next_check = Clock::now() + kCheckEvery;
        }
        const double t_sample = sensor.sample_time(k_sample);
        const double t_ready = converting.empty() ? kInf : converting.front().t_ready;
        const double t_record = in.record_t_s[k_record];
        const double t = std::min({t_sample, t_ready, t_decide, t_record});
        const double now = t + kTol;
        if (stop_at_every_event || t_sample <= now || t_record <= now) plant.advance_to(t);
        if (t_sample <= now) {
            converting.push_back(sensor.read(k_sample, plant.T_probe()));
            ++k_sample;
        }
        while (!converting.empty() && converting.front().t_ready <= now) {
            newest = converting.front();
            converting.pop_front();
            inbox.push_back(newest);
            out.readings.insert(out.readings.end(), {newest.t_sample, newest.t_ready, newest.T_C});
        }
        if (t_decide <= now) {
            if (t_decide < in.t_end_s - kTol) {
                decide(k_decide, t_decide);
                ++k_decide;
            }
            t_decide = in.decide_every_reading
                           ? sensor.ready_time(k_decide)
                           : origin + static_cast<double>(k_decide) * in.heater.period_s;
            if (t_decide <= now) t_decide = kInf;  // reached the end: no more decisions
        }
        if (t_record <= now) {
            out.plant.add(plant);
            ++k_record;
        }
    }
    return out;
}

}  // namespace bathsim
