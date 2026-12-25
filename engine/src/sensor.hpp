// The temperature sensors: when they take readings, how old those are, noise and rounding.
#pragma once

#include <cmath>
#include <vector>

#include "blocks.hpp"

namespace bathsim {

// Every sensor is this one with some numbers fixed.
struct SensorSettings {
    double sample_period_s = 1;
    double latency_s = 0;     // from taking a sample to having the reading
    double resolution_C = 0;  // 0 = no rounding
    double noise_std_C = 0;
};

struct SensorInfo : BlockInfo {
    SensorSettings (*make)(ParamReader&) = nullptr;
};

const std::vector<SensorInfo>& sensors();

class Sensor {
public:
    // `noise` has random numbers with standard deviation 1, one per sample. It may be empty if
    // the sensor has no noise.
    Sensor(const SensorSettings& settings, const std::vector<double>& noise)
        : s_(settings), noise_(noise) {}

    double sample_time(long k) const { return static_cast<double>(k) * s_.sample_period_s; }
    double ready_time(long k) const { return sample_time(k) + s_.latency_s; }
    // The reading from sample k, for a true probe temperature T.
    Reading read(long k, double T) const {
        if (s_.noise_std_C > 0) T += s_.noise_std_C * noise_.at(static_cast<std::size_t>(k));
        const double step = s_.resolution_C;
        if (step > 0) T = std::floor(T / step + 0.5) * step;
        return {sample_time(k), ready_time(k), T};
    }

private:
    const SensorSettings& s_;
    const std::vector<double>& noise_;
};

}  // namespace bathsim
