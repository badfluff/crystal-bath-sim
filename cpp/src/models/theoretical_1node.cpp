// The simplest possible bath. All heat capacity sits in the water, the heater warms it directly,
// and one thermal resistance connects it to the room. The probe reads the water exactly.
//
//     C · dT/dt = u − (T − T_room) / R
//
// It isn't realistic, but it has an exact solution, so it is the reference for the solver tests.
// With constant heater power u:
//
//     T(t) = T_room + u·R + (T0 − T_room − u·R) · exp(−t / (R·C))
//
// See docs/models/model-implementation-guide.md section 2.3.
#include "../models.hpp"

namespace bathsim {
namespace {

constexpr const char* kSource = "model guide 2.3 (teaching defaults, close to the session 5 fit)";

class Theoretical1Node : public Model {
public:
    explicit Theoretical1Node(ParamReader& p)
        : C(p("C_water_J_per_K")), R(p("R_water_room_K_per_W")) {}
    const Names& state_names() const override {
        static const Names names = {"T_water"};
        return names;
    }
    State derivatives(const State& x, double u, const Env& env) const override {
        return {(u - (x[0] - env.T_room) / R) / C};
    }
    double T_probe(const State& x, const Env&) const override { return x[0]; }
    const Names& output_names() const override {
        static const Names names = {"T_probe", "T_water", "P_loss_W"};
        return names;
    }
    void outputs(const State& x, const Env& env, double* out) const override {
        out[0] = x[0];
        out[1] = x[0];
        out[2] = (x[0] - env.T_room) / R;
    }

private:
    double C, R;
};

}  // namespace

ModelInfo theoretical_1node() {
    ModelInfo info;
    info.name = "theoretical_1node";
    info.description =
        "Teaching and test baseline: one heat capacity, one loss resistance, heater "
        "straight into the water. Has a closed-form solution.";
    info.params = {
        {"C_water_J_per_K", 4400, 500, 20000, "J/K", "Heat capacity of water + beaker", kSource},
        {"R_water_room_K_per_W", 1.28, 0.1, 10, "K/W", "Water -> room thermal resistance", kSource},
    };
    info.family = "physics";
    info.default_param_set = "default";
    info.make = make_a<Theoretical1Node>;
    return info;
}

}  // namespace bathsim
