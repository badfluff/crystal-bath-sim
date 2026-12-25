// The bath as it moves through time: model, solver, delayed heater power and surroundings.
#pragma once

#include <algorithm>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "models.hpp"
#include "signals.hpp"
#include "solvers.hpp"

namespace bathsim {

struct PlantInput {
    std::string model;
    ParamMap model_params;
    std::vector<double> x0;
    double u_before_W = 0;  // heater power before the start
    Solver solver;
    EnvSignal env;
    std::vector<double> record_t_s;  // when to store the state, in time order
};

class Plant {
public:
    explicit Plant(const PlantInput& in)
        : model_(make_model(in.model, in.model_params)),
          solver_(in.solver),
          env_(in.env),
          delay_(model_->input_delay_s(), in.u_before_W) {
        if (in.x0.size() != model_->state_names().size()) {
            throw std::invalid_argument("wrong number of starting values for " + in.model);
        }
        std::copy(in.x0.begin(), in.x0.end(), x_.begin());
    }

    // Solvers must never step across a jump, so time is split at every change on the way.
    void advance_to(double t) {
        if (t - t_ <= kTol) return;
        edges_.assign({t_, t});
        delay_.add_changes(t_, t, edges_);
        env_.add_changes(t_, t, edges_);
        std::sort(edges_.begin(), edges_.end());
        edges_.erase(std::unique(edges_.begin(), edges_.end()), edges_.end());
        for (std::size_t i = 0; i + 1 < edges_.size(); ++i) {
            const double a = edges_[i], b = edges_[i + 1];
            const double middle = 0.5 * (a + b);  // safely away from both jumps
            x_ = solver_.advance(*model_, x_, delay_.at(middle), env_.at(middle), b - a);
        }
        t_ = t;
        delay_.prune(t);
    }

    void set_power(double t, double watts) { delay_.push(t, watts); }
    double power_at(double t) const { return delay_.at(t); }
    const Env& env() const { return env_.at(t_ + kTol); }
    double T_probe() const { return model_->T_probe(x_, env()); }
    const State& state() const { return x_; }
    const Model& model() const { return *model_; }
    double time() const { return t_; }

private:
    std::unique_ptr<Model> model_;
    Solver solver_;
    const EnvSignal& env_;
    DelayLine delay_;
    State x_{};
    double t_ = 0;
    std::vector<double> edges_;
};

// What both kinds of run store at every recording time. Tables are stored row after row.
struct PlantRecord {
    std::vector<double> states;   // n_records × model states
    std::vector<double> outputs;  // n_records × model outputs
    std::vector<double> applied;  // n_records × (delayed heater power, room temperature)

    void reserve(const Model& model, std::size_t n_records) {
        states.reserve(n_records * model.state_names().size());
        outputs.reserve(n_records * model.output_names().size());
        applied.reserve(n_records * 2);
    }
    void add(const Plant& plant) {
        const Model& model = plant.model();
        const State& x = plant.state();
        states.insert(states.end(), x.begin(), x.begin() + model.n_states());
        double values[kMaxOutputs];
        model.outputs(x, plant.env(), values);
        outputs.insert(outputs.end(), values, values + model.output_names().size());
        applied.insert(applied.end(), {plant.power_at(plant.time() + kTol), plant.env().T_room});
    }
};

}  // namespace bathsim
