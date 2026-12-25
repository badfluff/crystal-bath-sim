// Data-driven models: one or two first-order lags after a dead time, fitted to logs.
//
//     inp  = K · u(t − theta)        the run loop applies the dead time theta
//     x1'  = (inp − x1) / tau1
//     x2'  = (x1 − x2) / tau2        second-order model only
//     T_probe = T_room + last x
//
// The states are degrees above room, not real temperatures of a part, so T_probe is the only
// output. As transfer functions from heater watts to the probe's rise above room:
//
//     FOPDT: G(s) = K e^(−θs) / (τ₁s + 1)
//     SOPDT: G(s) = K e^(−θs) / ((τ₁s + 1)(τ₂s + 1))
//
// See docs/models/model-implementation-guide.md section 3 and model-B-rough-constants.md.
#include "../models.hpp"

namespace bathsim {
namespace {

constexpr const char* kFit = "fit session_5, 2026-12-21 (model-B-rough-constants)";

class LagChain : public Model {
public:
    double input_delay_s() const override { return theta; }
    State rest(double) const override { return {}; }
    double T_probe(const State& x, const Env& env) const override {
        return env.T_room + x[static_cast<std::size_t>(n_states() - 1)];
    }
    const Names& output_names() const override {
        static const Names names = {"T_probe"};
        return names;
    }
    void outputs(const State& x, const Env& env, double* out) const override {
        out[0] = T_probe(x, env);
    }

protected:
    explicit LagChain(ParamReader& p) : K(p("K_K_per_W")), theta(p("theta_s")) {}
    double K, theta;
};

class EmpiricalFOPDT : public LagChain {
public:
    explicit EmpiricalFOPDT(ParamReader& p) : LagChain(p), tau1(p("tau1_s")) {}
    const Names& state_names() const override {
        static const Names names = {"x1"};
        return names;
    }
    State derivatives(const State& x, double u, const Env&) const override {
        return {(K * u - x[0]) / tau1};
    }

private:
    double tau1;
};

class EmpiricalSOPDT : public LagChain {
public:
    explicit EmpiricalSOPDT(ParamReader& p)
        : LagChain(p), tau1(p("tau1_s")), tau2(p("tau2_s")) {}
    const Names& state_names() const override {
        static const Names names = {"x1", "x2"};
        return names;
    }
    State derivatives(const State& x, double u, const Env&) const override {
        return {(K * u - x[0]) / tau1, (x[0] - x[1]) / tau2};
    }

private:
    double tau1, tau2;
};

}  // namespace

ModelInfo empirical_fopdt() {
    ModelInfo info;
    info.name = "empirical_fopdt";
    info.description =
        "First-order-plus-dead-time fit. Fits this plant poorly (RMS 0.58 °C on session "
        "5). Use for comparison with tuning rules, not for controller design.";
    info.params = {
        {"K_K_per_W", 1.552, 0.2, 5, "K/W", "Steady-state gain", kFit},
        {"tau1_s", 8205, 100, 50000, "s", "Time constant", kFit, Scale::log},
        {"theta_s", 120, 0, 600, "s", "Dead time", kFit},
    };
    info.family = "data-driven";
    info.default_param_set = "session5_2026-12-21";
    info.make = make_a<EmpiricalFOPDT>;
    return info;
}

ModelInfo empirical_sopdt() {
    ModelInfo info;
    info.name = "empirical_sopdt";
    info.description =
        "Default data-driven model: two lags (plate about 3 min, water about 1.8 h) plus "
        "a short delay, fitted to logs. Ships with constants from session 5.";
    info.params = {
        {"K_K_per_W", 1.278, 0.2, 5, "K/W", "Steady-state gain", kFit},
        {"tau1_s", 167.3, 5, 3000, "s", "Fast lag (hot plate)", kFit, Scale::log},
        {"tau2_s", 6368, 500, 50000, "s", "Slow lag (water vs losses)", kFit, Scale::log},
        {"theta_s", 10, 0, 600, "s",
         "Dead time (probe + conversion)", "grid search session_5, 2026-12-21"},
    };
    info.family = "data-driven";
    info.default_param_set = "session5_2026-12-21";
    info.make = make_a<EmpiricalSOPDT>;
    return info;
}

}  // namespace bathsim
