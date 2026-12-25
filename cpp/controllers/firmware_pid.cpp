// The PID that runs on the ESP32. Same as controllers/firmware_pid.py, which explains the ideas,
// and as PIDController.hpp in the firmware, except that it uses double and is called once per
// PWM period.
#include <bathsim/controller.hpp>

#include <cmath>

using namespace bathsim;

class FirmwarePID {
public:
    static constexpr ParamInfo params[] = {
        {"Kp", 0.05, 0, 1, "1/°C", "Duty per degree of error"},
        {"Ki", 0.0003, 0, 0.01, "1/(°C·s)", "Integral gain"},
        {"Kd_rising", 15, 0, 500, "s/°C", "Brake while the temperature rises"},
        {"Kd_falling", 5, 0, 500, "s/°C", "Push while the temperature falls"},
        {"deriv_window_s", 30, 1, 200, "s", "History used for the slope fit"},
        {"integral_band_C", 3, 0, 100, "°C", "The integral only learns within this error"},
    };
    static constexpr const char* telemetry_names[] = {"p_term", "i_term", "d_term",
                                                      "slope_C_per_s"};

    explicit FirmwarePID(const double* p)
        : Kp(p[0]), Ki(p[1]), Kd_rising(p[2]), Kd_falling(p[3]), window_s(p[4]), band_C(p[5]) {}

    void reset(double initial_duty) {
        integral = last_output = clamp(initial_duty);
        p_term = d_term = slope = 0;
        head = count = 0;
    }

    double update(const Context& ctx) {
        if (ctx.dt <= 0) return last_output;  // the firmware skips the very first sample too
        const double error = ctx.setpoint - ctx.measured;

        // Derivative on measurement
        for (const Reading& r : ctx.readings) push_sample(r.t_sample, r.T_C);
        slope = window_slope();
        const double Kd = slope >= 0 ? Kd_rising : Kd_falling;
        p_term = Kp * error;
        d_term = -Kd * slope;

        // Integral: only near the setpoint, and never further into saturation
        const bool within_band = std::fabs(error) <= band_C;
        const double candidate = within_band ? integral + Ki * error * ctx.dt : integral;
        const double output = p_term + d_term + candidate;
        if (output >= 1) {
            if (within_band && error < 0) integral = candidate;
        } else if (output <= 0) {
            if (within_band && error > 0) integral = candidate;
        } else {
            integral = candidate;
        }

        integral = clamp(integral);
        last_output = clamp(output);
        return last_output;
    }

    void telemetry(double* out) const {
        out[0] = p_term;
        out[1] = integral;
        out[2] = d_term;
        out[3] = slope;
    }

private:
    static constexpr int kMaxSamples = 256;  // kDerivBufferMax in the firmware

    static double clamp(double x) { return x < 0 ? 0 : x > 1 ? 1 : x; }

    // Adds a sample to the ring buffer and drops those older than the window, keeping two.
    void push_sample(double t, double y) {
        const int tail = (head + count) % kMaxSamples;
        times[tail] = t;
        temps[tail] = y;
        if (count < kMaxSamples) {
            ++count;
        } else {
            head = (head + 1) % kMaxSamples;  // full: the oldest was overwritten
        }
        while (count > 2 && t - times[head] > window_s) {
            head = (head + 1) % kMaxSamples;
            --count;
        }
    }

    // Least-squares slope of the stored samples, in °C/s.
    double window_slope() const {
        if (count < 2) return 0;
        const double t0 = times[head];
        double sum_t = 0, sum_y = 0, sum_tt = 0, sum_ty = 0;
        for (int i = 0; i < count; ++i) {
            const int j = (head + i) % kMaxSamples;
            const double t = times[j] - t0;
            sum_t += t;
            sum_y += temps[j];
            sum_tt += t * t;
            sum_ty += t * temps[j];
        }
        const double denom = count * sum_tt - sum_t * sum_t;
        if (std::fabs(denom) < 1e-9) return 0;
        return (count * sum_ty - sum_t * sum_y) / denom;
    }

    double Kp, Ki, Kd_rising, Kd_falling, window_s, band_C;
    double integral = 0, last_output = 0, p_term = 0, d_term = 0, slope = 0;
    double times[kMaxSamples], temps[kMaxSamples];
    int head = 0, count = 0;
};

BATHSIM_CONTROLLER(FirmwarePID, "firmware_pid",
                   "The PID from the ESP32 firmware: slope-based D, banded integral, anti-windup")
