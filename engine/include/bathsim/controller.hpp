// The one file a C++ controller includes. It is shared by the simulator and the ESP32 firmware,
// so it is plain C++17: nothing from Arduino, Windows, Linux or Python.
//
//     #include <bathsim/controller.hpp>
//     using namespace bathsim;
//
//     class MyP {
//     public:
//         static constexpr ParamInfo params[] = {
//             // name, default, min, max, unit, description
//             {"Kp", 0.05, 0, 1, "1/°C", "Duty per degree of error"},
//         };
//         explicit MyP(const double* p) : Kp(p[0]) {}         // same order as the list above
//         void reset(double initial_duty) {}
//         double update(const Context& ctx) { return Kp * (ctx.setpoint - ctx.measured); }
//     private:
//         double Kp;
//     };
//
//     BATHSIM_CONTROLLER(MyP, "my_p", "Proportional only")
//
// To plot internal values, also give the class these two:
//
//         static constexpr const char* telemetry_names[] = {"integral"};
//         void telemetry(double* out) const { out[0] = integral; }
#pragma once

#include <cstdint>
#include <type_traits>

namespace bathsim {

// Raised whenever anything in this file changes in a way that needs controllers to be recompiled.
constexpr std::int32_t kControllerApiVersion = 1;

// One finished sensor reading.
struct Reading {
    double t_sample;  // when the temperature was taken, in seconds
    double t_ready;   // when the controller could first see it
    double T_C;       // reported temperature
};

// The readings since the previous decision, oldest first. Works in a range-based for loop.
//
// This only points at the readings; the caller stores them (like std::span in C++20). They are
// valid until update() returns, so copy any values you want to keep.
class Readings {
public:
    Readings() = default;
    Readings(const Reading* first, std::int32_t count) : first_(first), count_(count) {}

    const Reading* begin() const { return first_; }
    const Reading* end() const { return first_ + count_; }
    std::int32_t size() const { return count_; }
    const Reading& operator[](std::int32_t i) const { return first_[i]; }

private:
    const Reading* first_ = nullptr;
    std::int32_t count_ = 0;
};

// Everything a controller may look at for one decision. The board must be able to know each of
// these too, so true water and plate temperatures are never here.
struct Context {
    double t = 0;              // time now, in seconds
    double dt = 0;             // seconds since the previous decision (0 if there was none)
    double setpoint = 0;       // target now, in °C
    double measured = 0;       // newest sensor reading, in °C
    double setpoint_rate = 0;  // slope of the target now, in °C per hour (negative = cooling)
    Readings readings;

    // Target at any time, to look ahead along a ramp.
    double setpoint_at(double time) const {
        return setpoint_fn ? setpoint_fn(setpoint_data, time) : setpoint;
    }

    // Filled in by whoever calls the controller.
    double (*setpoint_fn)(const void* data, double time) = nullptr;
    const void* setpoint_data = nullptr;
};

enum class Scale : std::int32_t { linear, log };  // which kind of slider suits a parameter

struct ParamInfo {
    const char* name;
    double value;  // default
    double min;
    double max;
    const char* unit;
    const char* doc;
    Scale scale = Scale::linear;
};

// How the simulator talks to a compiled controller: plain functions and data only.
struct ControllerApi {
    std::int32_t version;
    const char* name;
    const char* doc;
    const ParamInfo* params;
    std::int32_t n_params;
    const char* const* telemetry_names;
    std::int32_t n_telemetry;
    void* (*create)(const double* params);
    void (*destroy)(void* self);
    void (*reset)(void* self, double initial_duty);
    double (*update)(void* self, const Context* ctx);
    void (*telemetry)(const void* self, double* out);
};

namespace detail {

template <class C, class = void>
struct ParamsOf {
    static const ParamInfo* list() { return nullptr; }
    static constexpr std::int32_t count = 0;
};
template <class C>
struct ParamsOf<C, std::void_t<decltype(C::params)>> {
    static const ParamInfo* list() { return C::params; }
    static constexpr std::int32_t count = std::extent_v<decltype(C::params)>;
};

template <class C, class = void>
struct TelemetryOf {
    static const char* const* names() { return nullptr; }
    static constexpr std::int32_t count = 0;
    static void read(const C&, double*) {}
};
template <class C>
struct TelemetryOf<C, std::void_t<decltype(C::telemetry_names)>> {
    static const char* const* names() { return C::telemetry_names; }
    static constexpr std::int32_t count = std::extent_v<decltype(C::telemetry_names)>;
    static void read(const C& c, double* out) { c.telemetry(out); }
};

template <class C>
const ControllerApi* controller_api(const char* name, const char* doc) {
    static const ControllerApi api = {
        kControllerApiVersion,
        name,
        doc,
        ParamsOf<C>::list(),
        ParamsOf<C>::count,
        TelemetryOf<C>::names(),
        TelemetryOf<C>::count,
        [](const double* p) -> void* { return new C(p); },
        [](void* self) { delete static_cast<C*>(self); },
        [](void* self, double duty) { static_cast<C*>(self)->reset(duty); },
        [](void* self, const Context* ctx) -> double { return static_cast<C*>(self)->update(*ctx); },
        [](const void* self, double* out) { TelemetryOf<C>::read(*static_cast<const C*>(self), out); },
    };
    return &api;
}

}  // namespace detail
}  // namespace bathsim

// Makes a class loadable. One per file, at the end.
//
// The simulator loads every file as its own library, so they can all use the same function name.
// The firmware links several files into one program, so there each class gets its own function:
// bathsim_controller_FirmwarePID() for the class FirmwarePID. BATHSIM_EMBEDDED chooses that form
// on a PC too, for the firmware's tests.
#if defined(ARDUINO) || defined(BATHSIM_EMBEDDED)
#define BATHSIM_CONTROLLER(Class, name, doc)                       \
    const bathsim::ControllerApi* bathsim_controller_##Class() {   \
        return bathsim::detail::controller_api<Class>(name, doc);  \
    }
#else
#ifdef _WIN32
#define BATHSIM_EXPORT __declspec(dllexport)
#else
#define BATHSIM_EXPORT __attribute__((visibility("default")))
#endif
#define BATHSIM_CONTROLLER(Class, name, doc)                                    \
    extern "C" BATHSIM_EXPORT const bathsim::ControllerApi* bathsim_controller() { \
        return bathsim::detail::controller_api<Class>(name, doc);               \
    }
#endif
