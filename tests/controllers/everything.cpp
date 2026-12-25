// A test controller whose output depends on every part of the context.
#include <bathsim/controller.hpp>

using namespace bathsim;

class Everything {
public:
    static constexpr ParamInfo params[] = {
        {"gain", 2, 0, 10, "1/°C", "Multiplies the error"},
        {"slow", 0.1, 0.01, 1, "", "On a log slider", Scale::log},
    };
    static constexpr const char* telemetry_names[] = {"n_readings", "sum_T", "ahead"};

    explicit Everything(const double* p) : gain(p[0]), slow(p[1]) {}

    void reset(double initial_duty) {
        start = initial_duty;
        n = sum = ahead = 0;
    }

    double update(const Context& ctx) {
        n = ctx.readings.size();
        sum = 0;
        for (const Reading& r : ctx.readings) sum += r.T_C + 100 * (r.t_ready - r.t_sample);
        ahead = ctx.setpoint_at(ctx.t + 10);
        return start + gain * (ctx.setpoint - ctx.measured) + slow * ctx.dt + ctx.setpoint_rate;
    }

    void telemetry(double* out) const {
        out[0] = n;
        out[1] = sum;
        out[2] = ahead;
    }

private:
    double gain, slow;
    double start = 0, n = 0, sum = 0, ahead = 0;
};

BATHSIM_CONTROLLER(Everything, "everything", "Uses every part of the context")
