// Physics models: heat flowing between the hot plate, the water, the tote and the room.
//
// theoretical_4node (the default physics model) is the beaker on the hot plate in a closed tote:
//
//     Q_pw   = (T_plate − T_water) / R_plate_water
//     Q_pt   = (T_plate − T_tote)  / R_plate_tote
//     Q_wt   = (T_water − T_tote)  / R_water_tote
//     Q_rad  = eps·σ·A_rad·((T_water+273.15)⁴ − (T_tote+273.15)⁴)     if radiation is "explicit"
//     Q_evap = k_evap · (p_sat(T_water) − rh_surround · p_sat(T_tote))   net evaporation
//     Q_tr   = (T_tote − T_room) / R_tote_room
//
//     C_plate · dT_plate/dt   = u − Q_pw − Q_pt
//     C_water · dT_water/dt   = Q_pw − Q_wt − Q_rad − Q_evap + P_stir     P_stir only if stirring
//     tau_probe · dT_probe/dt = T_water − T_probe
//     C_tote · dT_tote/dt     = Q_wt + Q_rad + Q_evap + Q_pt − Q_tr
//
// Evaporated water condenses inside the tote, so its heat reappears in the tote equation.
// Evaporation is net: with saturated surroundings (rh_surround = 1) it stops when water and tote
// are equally warm, so the bath settles exactly at the temperature around it.
//
// theoretical_3node is the same beaker and plate on an open bench: T_room takes the place of
// T_tote everywhere, and the tote equation is gone.
//
// Think of it as a circuit: temperature = voltage, heat flow = current, heat capacity =
// capacitor, thermal resistance = resistor, heater = current source, room = voltage source.
//
// See docs/models/model-implementation-guide.md sections 2.1-2.2 and model-A-theoretical.md.
#include <cmath>

#include "../models.hpp"

namespace bathsim {
namespace {

constexpr const char* kFirstPrinciples = "first principles, model-A §4";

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
          explicit_radiation(p("radiation") != 0.0) {}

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
    const Names& state_names() const override {
        static const Names names = {"T_plate", "T_water", "T_probe", "T_tote"};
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
    const Names& output_names() const override {
        static const Names names = {"T_probe", "T_water",  "T_plate",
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
    const Names& state_names() const override {
        static const Names names = {"T_plate", "T_water", "T_probe"};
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
    const Names& output_names() const override {
        static const Names names = {"T_probe", "T_water", "T_plate", "P_loss_W",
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

// The parameters both models share, followed by a model's own.
std::vector<Param> with_common(const std::vector<Param>& own) {
    std::vector<Param> all = {
        {"V_water_L", 1, 0.2, 2, "L", "Liquid volume", kFirstPrinciples},
        {"rho_liquid_kg_per_L", 1, 0.9, 1.6, "kg/L",
         "Density (salt solutions are denser)", kFirstPrinciples},
        {"c_liquid_J_per_kgK", 4186, 2500, 4200, "J/(kg·K)",
         "Specific heat (solutions are lower)", kFirstPrinciples},
        {"C_beaker_J_per_K", 210, 0, 600, "J/K", "Glass beaker + stir bar", kFirstPrinciples},
        {"C_plate_J_per_K", 500, 100, 2000, "J/K", "Plate top + element", kFirstPrinciples},
        {"R_plate_water_K_per_W", 0.4, 0.05, 2, "K/W",
         "Plate -> glass bottom -> water", kFirstPrinciples},
        {"tau_probe_s", 10, 0.5, 60, "s", "Probe thermal lag", kFirstPrinciples},
        {"P_stir_W", 2, 0, 10, "W", "Stirrer heat into water", kFirstPrinciples},
        {"k_evap_W_per_kPa", 0.02, 0, 3, "W/kPa",
         "Evaporation (lidded ~0.02, open ~1-2)", kFirstPrinciples},
        {"rh_surround", 1, 0, 1, "",
         "Relative humidity of the surroundings (tote air, or room for 3-node)",
         "model guide 2.1 (net evaporation)"},
        {"eps", 0.9, 0, 1, "", "Emissivity (explicit radiation only)", kFirstPrinciples},
        {"A_rad_m2", 0.047, 0, 0.2, "m²", "Radiating area, beaker side + top", kFirstPrinciples},
        choice("radiation", {"lumped", "explicit"},
               "lumped: radiation folded into the wall resistance; explicit: T⁴ law"),
    };
    all.insert(all.end(), own.begin(), own.end());
    return all;
}

}  // namespace

ModelInfo theoretical_4node() {
    ModelInfo info;
    info.name = "theoretical_4node";
    info.description =
        "Default physics model. Full lumped energy balance for the beaker-on-hot-plate-"
        "inside-a-closed-tote setup.";
    info.params = with_common({
        {"C_tote_J_per_K", 3000, 500, 20000, "J/K",
         "Tote air + inner walls + plate base", kFirstPrinciples, Scale::log},
        {"R_plate_tote_K_per_W", 3, 0.5, 20, "K/W",
         "Plate rim/housing -> tote air", kFirstPrinciples},
        {"R_water_tote_K_per_W", 2, 0.5, 10, "K/W",
         "Beaker walls + lid -> tote air", kFirstPrinciples},
        {"R_tote_room_K_per_W", 0.4, 0.05, 3, "K/W", "Tote walls -> room", kFirstPrinciples},
    });
    info.family = "physics";
    info.default_param_set = "first_principles";
    info.make = make_a<Theoretical4Node>;
    return info;
}

ModelInfo theoretical_3node() {
    ModelInfo info;
    info.name = "theoretical_3node";
    info.description =
        "Same beaker and plate on an open bench: they lose heat to the room directly (no "
        "tote). Also shows how much the tote matters.";
    info.params = with_common({
        {"R_plate_room_K_per_W", 3, 0.5, 20, "K/W", "Plate rim/housing -> room", kFirstPrinciples},
        {"R_water_room_K_per_W", 2, 0.5, 10, "K/W", "Beaker walls + lid -> room", kFirstPrinciples},
    });
    info.family = "physics";
    info.default_param_set = "first_principles";
    info.make = make_a<Theoretical3Node>;
    return info;
}

}  // namespace bathsim
