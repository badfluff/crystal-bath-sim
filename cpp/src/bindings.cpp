// What Python can call. Only this file knows about Python.
#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/function.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <functional>
#include <memory>
#include <tuple>

#include "controller_library.hpp"
#include "loop.hpp"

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
    d["states"] = table(std::move(out.states), out.n_states);
    d["outputs"] = table(std::move(out.outputs), out.n_outputs);
    d["applied"] = table(std::move(out.applied), 2);
    d["decisions"] = table(std::move(out.decisions), out.n_decision_columns);
    d["readings"] = table(std::move(out.readings), 3);
    d["power"] = table(std::move(out.power), 2);
    d["output_names"] = out.output_names;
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

}  // namespace

NB_MODULE(_engine, m) {
    nb::class_<RunInput>(m, "RunInput")
        .def(nb::init<>())
        .def("set_model",
             [](RunInput& in, std::string name, ParamMap params, std::vector<double> x0,
                double u_before_W, double duty_before) {
                 in.model = std::move(name);
                 in.model_params = std::move(params);
                 in.x0 = std::move(x0);
                 in.u_before_W = u_before_W;
                 in.duty_before = duty_before;
             },
             nb::kw_only(), nb::arg("name"), nb::arg("params"), nb::arg("x0"),
             nb::arg("u_before_W"), nb::arg("duty_before"))
        .def("set_solver",
             [](RunInput& in, std::string name, double max_step_s) {
                 in.solver = std::move(name);
                 in.max_step_s = max_step_s;
             },
             nb::kw_only(), nb::arg("name"), nb::arg("max_step_s"))
        .def("set_sensor",
             [](RunInput& in, double sample_period_s, double latency_s, double resolution_C,
                double noise_std_C, const Array& noise) {
                 in.sensor = {sample_period_s, latency_s, resolution_C, noise_std_C,
                              {noise.data(), noise.data() + noise.size()}};
             },
             nb::kw_only(), nb::arg("sample_period_s"), nb::arg("latency_s"),
             nb::arg("resolution_C"), nb::arg("noise_std_C"), nb::arg("noise"))
        .def("set_heater",
             [](RunInput& in, bool switching, double P_rated_W, double period_s) {
                 in.heater = {switching, P_rated_W, period_s};
             },
             nb::kw_only(), nb::arg("switching"), nb::arg("P_rated_W"), nb::arg("period_s"))
        .def("set_env",
             [](RunInput& in, std::pair<double, bool> before, std::vector<double> times,
                const std::vector<std::pair<double, bool>>& values) {
                 if (times.size() != values.size()) {
                     throw std::invalid_argument("times and values differ in length");
                 }
                 in.env = {{before.first, before.second}, std::move(times), {}};
                 for (const auto& [T_room, stirrer_on] : values) {
                     in.env.values.push_back({T_room, stirrer_on});
                 }
             },
             nb::kw_only(), nb::arg("before"), nb::arg("times"), nb::arg("values"))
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
    m.def("model_names", &model_names);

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
