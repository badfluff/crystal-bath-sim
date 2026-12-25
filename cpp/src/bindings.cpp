// What Python can call. Only this file knows about Python.
#include <nanobind/nanobind.h>
#include <nanobind/stl/function.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include <functional>
#include <tuple>

#include "controller_library.hpp"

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

}  // namespace

NB_MODULE(_engine, m) {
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
