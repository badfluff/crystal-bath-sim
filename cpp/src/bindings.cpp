// What Python can call. Only this file knows about Python.
#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/function.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/unique_ptr.h>
#include <nanobind/stl/vector.h>

#include <algorithm>
#include <functional>
#include <memory>
#include <tuple>

#include "analysis.hpp"
#include "controller_library.hpp"
#include "loop.hpp"
#include "open_loop.hpp"

namespace nb = nanobind;
using namespace bathsim;

namespace {

using SetpointFn = std::function<double(double)>;

nb::list params_of(const ControllerLibrary& lib) {
    nb::list out;
    const ControllerApi& api = lib.api();
    for (int i = 0; i < api.n_params; ++i) {
        const ParamInfo& p = api.params[i];
        nb::dict d;
        d["name"] = p.name;
        d["default"] = p.value;
        d["min"] = p.min;
        d["max"] = p.max;
        d["unit"] = p.unit;
        d["doc"] = p.doc;
        d["log"] = p.scale == Scale::log;
        out.append(d);
    }
    return out;
}

std::vector<std::string> telemetry_names_of(const ControllerLibrary& lib) {
    const ControllerApi& api = lib.api();
    return {api.telemetry_names, api.telemetry_names + api.n_telemetry};
}

// One decision, asked for from Python.
double update_from_python(CompiledController& c, double t, double dt, double setpoint,
                          double measured,
                          const std::vector<std::tuple<double, double, double>>& readings,
                          double setpoint_rate, const SetpointFn& setpoint_at) {
    std::vector<Reading> list;
    list.reserve(readings.size());
    for (const auto& [t_sample, t_ready, T] : readings) list.push_back({t_sample, t_ready, T});
    Context ctx;
    ctx.t = t;
    ctx.dt = dt;
    ctx.setpoint = setpoint;
    ctx.measured = measured;
    ctx.setpoint_rate = setpoint_rate;
    ctx.readings = Readings(list.data(), static_cast<std::int32_t>(list.size()));
    ctx.setpoint_data = &setpoint_at;
    ctx.setpoint_fn = [](const void* fn, double time) {
        return (*static_cast<const SetpointFn*>(fn))(time);
    };
    return c.update(ctx);
}

std::vector<double> telemetry_of(const CompiledController& c) {
    std::vector<double> out(static_cast<std::size_t>(c.n_telemetry()));
    c.telemetry(out.data());
    return out;
}

// ---- running the loop -----------------------------------------------------------------------

using Array = nb::ndarray<const double, nb::ndim<1>, nb::c_contig, nb::device::cpu>;

// A NumPy array with `columns` columns that takes over the vector's memory.
nb::object table(std::vector<double>&& values, int columns) {
    auto owned = std::make_unique<std::vector<double>>(std::move(values));
    const std::size_t rows = columns ? owned->size() / static_cast<std::size_t>(columns) : 0;
    double* data = owned->data();
    nb::capsule owner(owned.release(),
                      [](void* p) noexcept { delete static_cast<std::vector<double>*>(p); });
    return nb::cast(nb::ndarray<nb::numpy, double, nb::ndim<2>>(
        data, {rows, static_cast<std::size_t>(columns)}, owner));
}

// A Python controller: `decide(t, dt, setpoint, measured, readings, setpoint_rate)` gives the
// duty. Its telemetry stays in Python.
class PythonController : public Controller {
public:
    PythonController(const nb::callable& decide, std::string name)
        : decide_(decide), name_(std::move(name)) {}
    std::string name() const override { return name_; }
    void reset(double) override {}  // done in Python before the run
    double update(const Context& c) override {
        nb::gil_scoped_acquire gil;
        nb::list readings;
        for (const Reading& r : c.readings) {
            readings.append(nb::make_tuple(r.t_sample, r.t_ready, r.T_C));
        }
        return nb::cast<double>(
            decide_(c.t, c.dt, c.setpoint, c.measured, readings, c.setpoint_rate));
    }
    int n_telemetry() const override { return 0; }
    void telemetry(double*) const override {}

private:
    const nb::callable& decide_;
    std::string name_;
};

void add_plant(nb::dict& d, PlantRecord&& r) {
    const int n = static_cast<int>(r.applied.size() / 2);
    const auto columns = [n](const std::vector<double>& v) {
        return n ? static_cast<int>(v.size()) / n : 0;
    };
    const int n_states = columns(r.states), n_outputs = columns(r.outputs);
    d["states"] = table(std::move(r.states), n_states);
    d["outputs"] = table(std::move(r.outputs), n_outputs);
    d["applied"] = table(std::move(r.applied), 2);
}

nb::dict run(const RunInput& in, Controller& controller, const nb::callable& check) {
    RunOutput out;
    {
        nb::gil_scoped_release release;  // other Python threads carry on meanwhile
        out = run_loop(in, controller, [&](double t) {
            nb::gil_scoped_acquire gil;
            check(t);
        });
    }
    nb::dict d;
    add_plant(d, std::move(out.plant));
    d["decisions"] = table(std::move(out.decisions), out.n_decision_columns);
    d["readings"] = table(std::move(out.readings), 3);
    d["power"] = table(std::move(out.power), 2);
    return d;
}

nb::dict run_python(const RunInput& in, const nb::callable& decide, std::string name,
                    const nb::callable& check) {
    PythonController controller(decide, std::move(name));
    return run(in, controller, check);
}

nb::dict run_compiled(const RunInput& in, const ControllerLibrary& library,
                      const std::vector<double>& params, const nb::callable& check) {
    CompiledController controller(library, params);
    return run(in, controller, check);
}

nb::dict run_known_power(const OpenLoopInput& in) {
    PlantRecord out;
    {
        nb::gil_scoped_release release;
        out = run_open_loop(in);
    }
    nb::dict d;
    add_plant(d, std::move(out));
    return d;
}

// ---- what the engine has ----------------------------------------------------------------------

nb::dict described(const BlockInfo& block) {
    nb::list params;
    for (const Param& p : block.params) {
        nb::dict d;
        d["name"] = p.name;
        d["doc"] = p.doc;
        if (p.choices.empty()) {
            d["default"] = p.value;
            d["min"] = p.min;
            d["max"] = p.max;
            d["unit"] = p.unit;
            d["log"] = p.scale == Scale::log;
            d["source"] = p.source;
        } else {
            d["choices"] = p.choices;
        }
        params.append(d);
    }
    nb::dict out;
    out["name"] = block.name;
    out["description"] = block.description;
    out["params"] = params;
    return out;
}

nb::dict described(const ModelInfo& info) {
    nb::dict out = described(static_cast<const BlockInfo&>(info));
    ParamMap defaults;
    for (const Param& p : info.params) defaults[p.name] = p.value;
    const auto model = make_block(info, defaults);
    out["family"] = info.family;
    out["default_param_set"] = info.default_param_set;
    out["state_names"] = model->state_names();
    out["output_names"] = model->output_names();
    return out;
}

template <class Info>
nb::list described(const std::vector<Info>& all) {
    nb::list out;
    for (const Info& info : all) out.append(described(info));
    return out;
}

nb::dict catalog() {
    nb::dict out;
    out["models"] = described(models());
    out["solvers"] = described(solvers());
    out["sensors"] = described(sensors());
    out["heaters"] = described(heaters());
    return out;
}

using Problems = std::vector<std::pair<std::string, std::string>>;

// Broken rules that involve several parameters of a sensor: (parameter, message).
Problems check_sensor(const std::string& name, const ParamMap& params) {
    const SensorInfo& info = find_block(sensors(), name, "sensor");
    Problems out;
    if (info.check) {
        for (const Problem& p : info.check(params)) out.emplace_back(p.param, p.message);
    }
    return out;
}

// ---- asking a model questions -----------------------------------------------------------------

using Values = std::vector<double>;

State state_from(const Model& m, const Values& x) {
    if (x.size() != m.state_names().size()) {
        throw std::invalid_argument("wrong number of state values");
    }
    State out{};
    std::copy(x.begin(), x.end(), out.begin());
    return out;
}

Values values_of(const Model& m, const State& x) { return {x.begin(), x.begin() + m.n_states()}; }

}  // namespace

NB_MODULE(_engine, m) {
    nb::class_<Model>(m, "Model")
        .def(nb::new_(&make_model), nb::arg("name"), nb::arg("params"))
        .def_prop_ro("state_names", &Model::state_names)
        .def_prop_ro("output_names", &Model::output_names)
        .def_prop_ro("input_delay_s", &Model::input_delay_s)
        .def("rest", [](const Model& m, double T_room) { return values_of(m, m.rest(T_room)); },
             nb::arg("T_room"))
        .def("derivatives",
             [](const Model& m, const Values& x, double u_W, double T_room, bool stirrer_on) {
                 return values_of(m, m.derivatives(state_from(m, x), u_W, {T_room, stirrer_on}));
             },
             nb::arg("x"), nb::arg("u_W"), nb::arg("T_room"), nb::arg("stirrer_on") = true)
        .def("outputs",
             [](const Model& m, const Values& x, double T_room) {
                 Values out(m.output_names().size());
                 m.outputs(state_from(m, x), {T_room, true}, out.data());
                 return out;
             },
             nb::arg("x"), nb::arg("T_room"))
        .def("steady_state",
             [](const Model& m, double T_probe, double T_room) {
                 const SteadyState s = steady_state(m, T_probe, {T_room, true});
                 return std::make_pair(values_of(m, s.x), s.u_W);
             },
             nb::arg("T_probe"), nb::arg("T_room"))
        .def("linearize",
             [](const Model& m, const Values& x, double T_room) {
                 Linearized s = linearize(m, state_from(m, x), {T_room, true});
                 const int n = m.n_states();
                 return nb::make_tuple(table(std::move(s.A), n), table(std::move(s.B), 2),
                                       table(std::move(s.C), n), table(std::move(s.D), 2));
             },
             nb::arg("x"), nb::arg("T_room"));

    nb::class_<PlantInput>(m, "PlantInput")
        .def("set_model",
             [](PlantInput& in, std::string name, ParamMap params, std::vector<double> x0,
                double u_before_W) {
                 in.model = std::move(name);
                 in.model_params = std::move(params);
                 in.x0 = std::move(x0);
                 in.u_before_W = u_before_W;
             },
             nb::kw_only(), nb::arg("name"), nb::arg("params"), nb::arg("x0"),
             nb::arg("u_before_W"))
        .def("set_solver",
             [](PlantInput& in, const std::string& name, const ParamMap& params) {
                 in.solver = make_block(find_block(solvers(), name, "solver"), params);
             },
             nb::kw_only(), nb::arg("name"), nb::arg("params"))
        .def("set_env",
             [](PlantInput& in, std::pair<double, bool> before, std::vector<double> times,
                const std::vector<std::pair<double, bool>>& values) {
                 if (times.size() != values.size()) {
                     throw std::invalid_argument("times and values differ in length");
                 }
                 in.env = {{before.first, before.second}, std::move(times), {}};
                 for (const auto& [T_room, stirrer_on] : values) {
                     in.env.values.push_back({T_room, stirrer_on});
                 }
             },
             nb::kw_only(), nb::arg("before"), nb::arg("times"), nb::arg("values"));

    nb::class_<OpenLoopInput, PlantInput>(m, "OpenLoopInput")
        .def(nb::init<>())
        .def("set_power",
             [](OpenLoopInput& in, std::vector<double> times, std::vector<double> watts) {
                 in.power_t_s = std::move(times);
                 in.power_W = std::move(watts);
             },
             nb::kw_only(), nb::arg("times"), nb::arg("watts"))
        .def("set_record_times",
             [](OpenLoopInput& in, std::vector<double> times) { in.record_t_s = std::move(times); },
             nb::arg("times"));

    nb::class_<RunInput, PlantInput>(m, "RunInput")
        .def(nb::init<>())
        .def("set_sensor",
             [](RunInput& in, const std::string& name, const ParamMap& params,
                const Array& noise) {
                 in.sensor = make_block(find_block(sensors(), name, "sensor"), params);
                 in.noise = {noise.data(), noise.data() + noise.size()};
             },
             nb::kw_only(), nb::arg("name"), nb::arg("params"), nb::arg("noise"))
        .def("set_heater",
             [](RunInput& in, const std::string& name, const ParamMap& params,
                double duty_before) {
                 in.heater = make_block(find_block(heaters(), name, "heater"), params);
                 in.duty_before = duty_before;
             },
             nb::kw_only(), nb::arg("name"), nb::arg("params"), nb::arg("duty_before"))
        .def("set_target",
             [](RunInput& in, const std::vector<std::tuple<double, double, double>>& pieces) {
                 if (pieces.empty()) throw std::invalid_argument("the target has no pieces");
                 in.target = {};
                 for (const auto& [t, T, rate] : pieces) {
                     in.target.t_start_s.push_back(t);
                     in.target.T_start_C.push_back(T);
                     in.target.rate_C_per_h.push_back(rate);
                 }
             },
             nb::kw_only(), nb::arg("pieces"))
        .def("set_timing",
             [](RunInput& in, bool decide_every_reading, double t_end_s, double record_dt_s,
                int n_records) {
                 in.decide_every_reading = decide_every_reading;
                 in.t_end_s = t_end_s;
                 in.record_dt_s = record_dt_s;
                 in.n_records = n_records;
             },
             nb::kw_only(), nb::arg("decide_every_reading"), nb::arg("t_end_s"),
             nb::arg("record_dt_s"), nb::arg("n_records"));

    m.def("run_python", &run_python, nb::arg("input"), nb::arg("decide"), nb::arg("name"),
          nb::arg("check"));
    m.def("run_compiled", &run_compiled, nb::arg("input"), nb::arg("library"), nb::arg("params"),
          nb::arg("check"));
    m.def("run_open_loop", &run_known_power, nb::arg("input"));
    m.def("catalog", &catalog);
    m.def("check_sensor", &check_sensor, nb::arg("name"), nb::arg("params"));

    nb::class_<ControllerLibrary>(m, "ControllerLibrary")
        .def(nb::init<const std::string&>(), nb::arg("path"))
        .def_prop_ro("name", [](const ControllerLibrary& l) { return l.api().name; })
        .def_prop_ro("doc", [](const ControllerLibrary& l) { return l.api().doc; })
        .def_prop_ro("params", &params_of)
        .def_prop_ro("telemetry_names", &telemetry_names_of);

    nb::class_<CompiledController>(m, "CompiledController")
        .def(nb::init<const ControllerLibrary&, const std::vector<double>&>(), nb::arg("library"),
             nb::arg("params"))
        .def("reset", &CompiledController::reset, nb::arg("initial_duty"))
        .def("update", &update_from_python, nb::arg("t"), nb::arg("dt"), nb::arg("setpoint"),
             nb::arg("measured"), nb::arg("readings"), nb::arg("setpoint_rate"),
             nb::arg("setpoint_at"))
        .def("telemetry", &telemetry_of);
}
