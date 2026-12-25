// The smallest possible controller: no parameters, no telemetry.
#include <bathsim/controller.hpp>

class Minimal {
public:
    explicit Minimal(const double*) {}
    void reset(double) {}
    double update(const bathsim::Context&) { return 0.25; }
};

BATHSIM_CONTROLLER(Minimal, "minimal", "Always a quarter")
