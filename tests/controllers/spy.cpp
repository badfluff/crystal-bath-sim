// Takes four duties in turn, and records everything it was shown as telemetry.
#include <bathsim/controller.hpp>

class Spy {
public:
    static constexpr bathsim::ParamInfo params[] = {
        {"d0", 1.5, -10, 10, "", "First duty"},
        {"d1", -0.3, -10, 10, "", "Second duty"},
        {"d2", 0.7, -10, 10, "", "Third duty"},
        {"d3", 0.2, -10, 10, "", "Fourth duty"},
    };
    static constexpr const char* telemetry_names[] = {
        "dt", "seen_setpoint", "seen_measured", "seen_rate", "ahead",   "n_readings",
        "first_ready", "last_ready", "last_T", "initial_duty"};

    explicit Spy(const double* p) : duties{p[0], p[1], p[2], p[3]} {}

    void reset(double duty) {
        n = 0;
        initial_duty = duty;
    }

    double update(const bathsim::Context& c) {
        const int count = c.readings.size();
        seen[0] = c.dt;
        seen[1] = c.setpoint;
        seen[2] = c.measured;
        seen[3] = c.setpoint_rate;
        seen[4] = c.setpoint_at(c.t + 300);
        seen[5] = count;
        seen[6] = count ? c.readings[0].t_ready : 0;
        seen[7] = count ? c.readings[count - 1].t_ready : 0;
        seen[8] = count ? c.readings[count - 1].T_C : 0;
        seen[9] = initial_duty;
        return duties[n++ % 4];
    }

    void telemetry(double* out) const {
        for (int i = 0; i < 10; ++i) out[i] = seen[i];
    }

private:
    double duties[4];
    double seen[10] = {};
    double initial_duty = 0;
    int n = 0;
};

BATHSIM_CONTROLLER(Spy, "spy", "Records what it sees")
