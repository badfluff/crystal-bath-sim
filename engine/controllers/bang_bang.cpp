// On/off control with hysteresis. Same as BangBang in controllers/basic.py.
#include <bathsim/controller.hpp>

using namespace bathsim;

class BangBang {
public:
    static constexpr ParamInfo params[] = {
        {"hysteresis_C", 0.5, 0, 10, "°C",
         "Full width of the band around the setpoint where the heater keeps its state "
         "(0 = plain on/off)"},
    };

    explicit BangBang(const double* p) : half(p[0] / 2) {}

    void reset(double initial_duty) { on = initial_duty >= 0.5; }

    double update(const Context& ctx) {
        if (ctx.measured < ctx.setpoint - half) {
            on = true;
        } else if (ctx.measured >= ctx.setpoint + half) {
            on = false;
        }
        return on ? 1.0 : 0.0;
    }

private:
    double half;
    bool on = false;
};

BATHSIM_CONTROLLER(BangBang, "bang_bang",
                   "Fully on below the setpoint, fully off above it, with hysteresis")
