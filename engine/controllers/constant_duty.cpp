// Holds one duty, whatever the temperature. Same as ConstantDuty in controllers/basic.py.
#include <bathsim/controller.hpp>

using namespace bathsim;

class ConstantDuty {
public:
    static constexpr ParamInfo params[] = {
        {"duty", 0.2, 0, 1, "", "Duty to hold, whatever the temperature"},
    };

    explicit ConstantDuty(const double* p) : duty(p[0]) {}
    void reset(double) {}
    double update(const Context&) { return duty; }

private:
    double duty;
};

BATHSIM_CONTROLLER(ConstantDuty, "constant_duty",
                   "Ignores the temperature and holds one duty (open loop)")
