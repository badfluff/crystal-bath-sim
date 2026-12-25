// An example C++ controller to copy and change. Try it with:
//
//     uv run --extra plot bathsim run configs/scenarios/my_pi_cpp.toml
//
// It is the same controller as my_pi.py. The simulator compiles this file by itself, the first
// time and after every edit. docs/cpp-controllers.md explains the parts.
#include <bathsim/controller.hpp>

using namespace bathsim;

class MyPI {
public:
    static constexpr ParamInfo params[] = {
        // name, default, min, max, unit, description
        {"Kp", 0.05, 0, 1, "1/°C", "Duty per degree of error"},
        {"Ki", 0.00002, 0, 0.01, "1/(°C·s)", "Integral gain"},
    };
    static constexpr const char* telemetry_names[] = {"integral"};

    explicit MyPI(const double* p) : Kp(p[0]), Ki(p[1]) {}  // same order as the list above

    void reset(double initial_duty) { integral = initial_duty; }

    double update(const Context& ctx) {
        const double error = ctx.setpoint - ctx.measured;
        integral += Ki * error * ctx.dt;
        return Kp * error + integral;
    }

    void telemetry(double* out) const { out[0] = integral; }

private:
    double Kp, Ki;
    double integral = 0;
};

BATHSIM_CONTROLLER(MyPI, "my_pi", "Plain PI, as simple as possible")
