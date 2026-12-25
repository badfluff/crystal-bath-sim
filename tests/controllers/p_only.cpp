// Proportional control, which can be solved by hand.
#include <bathsim/controller.hpp>

class POnly {
public:
    static constexpr bathsim::ParamInfo params[] = {{"Kp", 0.02, 0, 10, "1/°C", "Gain"}};
    explicit POnly(const double* p) : Kp(p[0]) {}
    void reset(double) {}
    double update(const bathsim::Context& c) { return Kp * (c.setpoint - c.measured); }

private:
    double Kp;
};

BATHSIM_CONTROLLER(POnly, "p_only", "Proportional control")
