// Controllers as the engine sees them, and loading compiled ones from a library file.
#pragma once

#include <string>
#include <vector>

#include "bathsim/controller.hpp"

namespace bathsim {

// Anything that can decide a duty: a compiled controller, or a Python one behind an adapter.
class Controller {
public:
    virtual ~Controller() = default;
    // For error messages.
    virtual std::string name() const = 0;
    virtual void reset(double initial_duty) = 0;
    virtual double update(const Context& ctx) = 0;
    virtual int n_telemetry() const = 0;
    virtual void telemetry(double* out) const = 0;
};

// An opened controller library. It stays loaded until the program ends, so controllers made from
// it can never outlive their code.
class ControllerLibrary {
public:
    explicit ControllerLibrary(const std::string& path);

    const ControllerApi& api() const { return *api_; }

private:
    const ControllerApi* api_;
};

class CompiledController : public Controller {
public:
    // `params` in the order of the library's list.
    CompiledController(const ControllerLibrary& library, const std::vector<double>& params);
    ~CompiledController() override;
    CompiledController(const CompiledController&) = delete;
    CompiledController& operator=(const CompiledController&) = delete;

    std::string name() const override { return api_.name; }
    void reset(double initial_duty) override { api_.reset(self_, initial_duty); }
    double update(const Context& ctx) override { return api_.update(self_, &ctx); }
    int n_telemetry() const override { return api_.n_telemetry; }
    void telemetry(double* out) const override { api_.telemetry(self_, out); }

private:
    const ControllerApi& api_;
    void* self_;
};

}  // namespace bathsim
