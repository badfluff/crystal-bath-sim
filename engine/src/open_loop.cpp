#include "open_loop.hpp"

namespace bathsim {

PlantRecord run_open_loop(const OpenLoopInput& in) {
    if (in.power_t_s.size() != in.power_W.size()) {
        throw std::invalid_argument("heater times and values differ in length");
    }
    Plant plant(in);
    PlantRecord out;
    out.reserve(plant.model(), in.record_t_s.size());
    std::size_t next = 0;
    for (const double t : in.record_t_s) {
        // Hand over only the changes up to here, which keeps the delay line short.
        for (; next < in.power_t_s.size() && in.power_t_s[next] <= t + kTol; ++next) {
            plant.set_power(in.power_t_s[next], in.power_W[next]);
        }
        plant.advance_to(t);
        out.add(plant);
    }
    return out;
}

}  // namespace bathsim
