#include "loop.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <deque>
#include <limits>
#include <stdexcept>

namespace bathsim {
namespace {

constexpr double kInf = std::numeric_limits<double>::infinity();
// How many events pass between calls of `check`.
constexpr long kCheckEvery = 2000;

class Sensor {
public:
    explicit Sensor(const SensorSettings& s) : s_(s) {}

    double sample_time(long k) const { return static_cast<double>(k) * s_.sample_period_s; }
    double ready_time(long k) const { return sample_time(k) + s_.latency_s; }
    Reading read(long k, double T) const {
        if (s_.noise_std_C > 0) T += s_.noise_std_C * s_.noise.at(static_cast<std::size_t>(k));
        const double step = s_.resolution_C;
        if (step > 0) T = std::floor(T / step + 0.5) * step;
        return {sample_time(k), ready_time(k), T};
    }

private:
    const SensorSettings& s_;
};

struct PowerChange {
    double t, watts;
};

// Heater power on [t0, t1) for one duty. The first entry is at t0. PWM periods run from `origin`.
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

[[noreturn]] void fail_bad_duty(const std::string& controller, double raw, double t) {
    char text[80];
    std::snprintf(text, sizeof text, " returned %g at t = %g s", raw, t);
    throw std::invalid_argument(controller + text);
}

}  // namespace

RunOutput run_loop(const RunInput& in, Controller& controller, const Check& check) {
    Plant plant(in);
    const Sensor sensor(in.sensor);
    const int n_telemetry = controller.n_telemetry();

    RunOutput out;
    out.n_decision_columns = 5 + n_telemetry;
    out.plant.reserve(plant.model(), static_cast<std::size_t>(in.n_records));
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

    long k_sample = 0, k_decide = 0, k_record = 0;
    double t_decide = origin;
    for (long n_events = 0; k_record < in.n_records; ++n_events) {
        if (n_events % kCheckEvery == 0) check(plant.time());
        const double t_sample = sensor.sample_time(k_sample);
        const double t_ready = converting.empty() ? kInf : converting.front().t_ready;
        const double t_record =
            std::min(static_cast<double>(k_record) * in.record_dt_s, in.t_end_s);
        const double t = std::min({t_sample, t_ready, t_decide, t_record});
        plant.advance_to(t);
        const double now = t + kTol;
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
