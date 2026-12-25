#include "sensor.hpp"

#include <cstdio>

namespace bathsim {
namespace {

SensorInfo ds18b20() {
    SensorInfo info;
    info.name = "ds18b20";
    info.description = "The real probe: a reading every 0.82 s, 0.75 s old, in 0.0625 °C steps";
    info.params = {
        {"sample_period_s", 0.82, 0.05, 60, "s", "Time between readings",
         "median spacing in sessions 2, 4, 5 and 15"},
        {"conversion_s", 0.75, 0, 5, "s",
         "Conversion time: how old a reading is when it arrives (0 turns this off)",
         "12-bit conversion time used by the firmware"},
        {"resolution_C", 0.0625, 0, 0.5, "°C", "Smallest step in the reading (0 = no rounding)",
         "DS18B20 at 12 bits"},
        {"noise_std_C", 0, 0, 1, "°C",
         "Random noise added before rounding (standard deviation)"},
    };
    info.check = [](const ParamMap& p) -> std::vector<Problem> {
        const double period = p.at("sample_period_s");
        if (p.at("conversion_s") <= period) return {};
        char text[120];
        std::snprintf(text, sizeof text,
                      "must not exceed sample_period_s (%g s): a new conversion can't start before "
                      "the last one ends",
                      period);
        return {{"conversion_s", text}};
    };
    info.make = [](ParamReader& p) -> SensorSettings {
        return {p("sample_period_s"), p("conversion_s"), p("resolution_C"), p("noise_std_C")};
    };
    return info;
}

SensorInfo ideal() {
    SensorInfo info;
    info.name = "ideal";
    info.description = "Exact probe temperature, with no rounding, noise or delay";
    info.params = {
        {"sample_period_s", 0.82, 0.05, 60, "s", "Time between readings", "same as ds18b20"},
    };
    info.make = [](ParamReader& p) -> SensorSettings { return {p("sample_period_s"), 0, 0, 0}; };
    return info;
}

}  // namespace

const std::vector<SensorInfo>& sensors() {
    static const std::vector<SensorInfo> all = {ds18b20(), ideal()};
    return all;
}

}  // namespace bathsim
