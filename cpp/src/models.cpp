#include "models.hpp"

#include <cmath>
#include <set>
#include <stdexcept>

namespace bathsim {
namespace {

// Hands out parameters by name, and remembers which ones were asked for.
class ParamReader {
public:
    ParamReader(const std::string& model, const ParamMap& params) : model_(model), params_(params) {}

    double operator()(const std::string& name) {
        const auto it = params_.find(name);
        if (it == params_.end()) throw std::invalid_argument(model_ + ": missing parameter " + name);
        used_.insert(name);
        return it->second;
    }
    void check_all_used() const {
        for (const auto& [name, value] : params_) {
            if (!used_.count(name)) {
                throw std::invalid_argument(model_ + ": unknown parameter " + name);
            }
        }
    }

private:
    const std::string& model_;
    const ParamMap& params_;
    std::set<std::string> used_;
};

// ---- empirical_fopdt and empirical_sopdt ----------------------------------------------------
// One or two first-order lags in degrees above room, after a dead time.

class LagChain : public Model {
public:
    double input_delay_s() const override { return theta; }
    State rest(double) const override { return {}; }
    double T_probe(const State& x, const Env& env) const override {
        return env.T_room + x[static_cast<std::size_t>(n_states() - 1)];
    }
    const std::vector<std::string>& output_names() const override {
        static const std::vector<std::string> names = {"T_probe"};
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
    const std::vector<std::string>& state_names() const override {
        static const std::vector<std::string> names = {"x1"};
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
    const std::vector<std::string>& state_names() const override {
        static const std::vector<std::string> names = {"x1", "x2"};
        return names;
    }
    State derivatives(const State& x, double u, const Env&) const override {
        return {(K * u - x[0]) / tau1, (x[0] - x[1]) / tau2};
    }

private:
    double tau1, tau2;
};

// ---- theoretical_1node ----------------------------------------------------------------------

class Theoretical1Node : public Model {
public:
    explicit Theoretical1Node(ParamReader& p)
        : C(p("C_water_J_per_K")), R(p("R_water_room_K_per_W")) {}
    const std::vector<std::string>& state_names() const override {
        static const std::vector<std::string> names = {"T_water"};
        return names;
    }
    State derivatives(const State& x, double u, const Env& env) const override {
        return {(u - (x[0] - env.T_room) / R) / C};
    }
    double T_probe(const State& x, const Env&) const override { return x[0]; }
    const std::vector<std::string>& output_names() const override {
        static const std::vector<std::string> names = {"T_probe", "T_water", "P_loss_W"};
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

// ---- theoretical_3node and theoretical_4node ------------------------------------------------
// States: plate, water, probe, and (4-node only) the air in the tote.

constexpr double kSigma = 5.670e-8;  // Stefan-Boltzmann constant, W/(m²·K⁴)
constexpr double kKelvin = 273.15;

// Saturation vapor pressure of water in kPa (Magnus formula).
double p_sat_kPa(double T) { return 0.61094 * std::exp(17.625 * T / (T + 243.04)); }

double pow4(double x) { return std::pow(x, 4.0); }

class PhysicsModel : public Model {
public:
    double T_probe(const State& x, const Env&) const override { return x[2]; }

protected:
    explicit PhysicsModel(ParamReader& p)
        : C_plate(p("C_plate_J_per_K")),
          C_water(p("V_water_L") * p("rho_liquid_kg_per_L") * p("c_liquid_J_per_kgK") +
                  p("C_beaker_J_per_K")),
          R_plate_water(p("R_plate_water_K_per_W")),
          tau_probe(p("tau_probe_s")),
          P_stir(p("P_stir_W")),
          k_evap(p("k_evap_W_per_kPa")),
          rh_surround(p("rh_surround")),
          eps(p("eps")),
          A_rad(p("A_rad_m2")),
          explicit_radiation(p("explicit_radiation") != 0.0) {}

    // Heat radiated and evaporated by the water to surroundings at T_amb.
    double q_rad(double Tw, double T_amb) const {
        if (!explicit_radiation) return 0.0;
        return eps * kSigma * A_rad * (pow4(Tw + kKelvin) - pow4(T_amb + kKelvin));
    }
    double q_evap(double Tw, double T_amb) const {
        return k_evap * (p_sat_kPa(Tw) - rh_surround * p_sat_kPa(T_amb));
    }
    double water_losses(double Tw, double T_amb, double R_water_amb) const {
        return (Tw - T_amb) / R_water_amb + q_rad(Tw, T_amb) + q_evap(Tw, T_amb);
    }
    double stirring(const Env& env) const { return env.stirrer_on ? P_stir : 0.0; }

    double C_plate, C_water, R_plate_water, tau_probe, P_stir, k_evap, rh_surround, eps, A_rad;
    bool explicit_radiation;
};

class Theoretical4Node : public PhysicsModel {
public:
    explicit Theoretical4Node(ParamReader& p)
        : PhysicsModel(p),
          C_tote(p("C_tote_J_per_K")),
          R_plate_tote(p("R_plate_tote_K_per_W")),
          R_water_tote(p("R_water_tote_K_per_W")),
          R_tote_room(p("R_tote_room_K_per_W")) {}
    const std::vector<std::string>& state_names() const override {
        static const std::vector<std::string> names = {"T_plate", "T_water", "T_probe", "T_tote"};
        return names;
    }
    State derivatives(const State& x, double u, const Env& env) const override {
        const auto [Tp, Tw, Ts, Tt] = x;
        const double q_pw = (Tp - Tw) / R_plate_water;
        const double q_pt = (Tp - Tt) / R_plate_tote;
        const double q_wt = (Tw - Tt) / R_water_tote;
        const double rad = q_rad(Tw, Tt);
        const double evap = q_evap(Tw, Tt);
        const double q_tr = (Tt - env.T_room) / R_tote_room;
        return {
            (u - q_pw - q_pt) / C_plate,
            (q_pw - q_wt - rad - evap + stirring(env)) / C_water,
            (Tw - Ts) / tau_probe,
            (q_wt + rad + evap + q_pt - q_tr) / C_tote,
        };
    }
    const std::vector<std::string>& output_names() const override {
        static const std::vector<std::string> names = {"T_probe", "T_water",  "T_plate",
                                                       "T_tote",  "P_loss_W", "P_into_water_W"};
        return names;
    }
    void outputs(const State& x, const Env&, double* out) const override {
        const auto [Tp, Tw, Ts, Tt] = x;
        out[0] = Ts;
        out[1] = Tw;
        out[2] = Tp;
        out[3] = Tt;
        out[4] = water_losses(Tw, Tt, R_water_tote);
        out[5] = (Tp - Tw) / R_plate_water;
    }

private:
    double C_tote, R_plate_tote, R_water_tote, R_tote_room;
};

class Theoretical3Node : public PhysicsModel {
public:
    explicit Theoretical3Node(ParamReader& p)
        : PhysicsModel(p),
          R_plate_room(p("R_plate_room_K_per_W")),
          R_water_room(p("R_water_room_K_per_W")) {}
    const std::vector<std::string>& state_names() const override {
        static const std::vector<std::string> names = {"T_plate", "T_water", "T_probe"};
        return names;
    }
    State derivatives(const State& x, double u, const Env& env) const override {
        const double Tp = x[0], Tw = x[1], Ts = x[2], Tr = env.T_room;
        const double q_pw = (Tp - Tw) / R_plate_water;
        const double q_pr = (Tp - Tr) / R_plate_room;
        const double q_loss = water_losses(Tw, Tr, R_water_room);
        return {
            (u - q_pw - q_pr) / C_plate,
            (q_pw - q_loss + stirring(env)) / C_water,
            (Tw - Ts) / tau_probe,
        };
    }
    const std::vector<std::string>& output_names() const override {
        static const std::vector<std::string> names = {"T_probe", "T_water", "T_plate", "P_loss_W",
                                                       "P_into_water_W"};
        return names;
    }
    void outputs(const State& x, const Env& env, double* out) const override {
        const double Tp = x[0], Tw = x[1], Ts = x[2];
        out[0] = Ts;
        out[1] = Tw;
        out[2] = Tp;
        out[3] = water_losses(Tw, env.T_room, R_water_room);
        out[4] = (Tp - Tw) / R_plate_water;
    }

private:
    double R_plate_room, R_water_room;
};

// ---- lookup by name -------------------------------------------------------------------------

using Maker = std::unique_ptr<Model> (*)(ParamReader&);

template <class M>
std::unique_ptr<Model> make(ParamReader& p) {
    return std::make_unique<M>(p);
}

// A new model needs a class above and a line here.
const std::map<std::string, Maker>& makers() {
    static const std::map<std::string, Maker> all = {
        {"empirical_fopdt", make<EmpiricalFOPDT>},
        {"empirical_sopdt", make<EmpiricalSOPDT>},
        {"theoretical_1node", make<Theoretical1Node>},
        {"theoretical_3node", make<Theoretical3Node>},
        {"theoretical_4node", make<Theoretical4Node>},
    };
    return all;
}

}  // namespace

std::unique_ptr<Model> make_model(const std::string& name, const ParamMap& params) {
    const auto it = makers().find(name);
    if (it == makers().end()) throw std::invalid_argument("no C++ model named " + name);
    ParamReader reader(name, params);
    auto model = it->second(reader);
    reader.check_all_used();
    return model;
}

std::vector<std::string> model_names() {
    std::vector<std::string> out;
    for (const auto& entry : makers()) out.push_back(entry.first);
    return out;
}

}  // namespace bathsim
