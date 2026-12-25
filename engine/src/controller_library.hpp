// Loading compiled controllers, and calling them.
#pragma once

#include <string>
#include <vector>

#include "bathsim/controller.hpp"

namespace bathsim {

// An opened controller library. It stays loaded until the program ends, so controllers made from
// it can never outlive their code.
class ControllerLibrary {
public:
    explicit ControllerLibrary(const std::string& path);

    const ControllerApi& api() const { return *api_; }

private:
    const ControllerApi* api_;
};

// One controller from a library, with its own parameters and memory.
class Controller {
public:
    // `params` in the order of the library's list.
    Controller(const ControllerLibrary& library, const std::vector<double>& params);
    ~Controller();
    Controller(const Controller&) = delete;
    Controller& operator=(const Controller&) = delete;

    std::string name() const { return api_.name; }
    void reset(double initial_duty) { api_.reset(self_, initial_duty); }
    double update(const Context& ctx) { return api_.update(self_, &ctx); }
    int n_telemetry() const { return api_.n_telemetry; }
    void telemetry(double* out) const { api_.telemetry(self_, out); }

private:
    const ControllerApi& api_;
    void* self_;
};

}  // namespace bathsim
