#include "controller_library.hpp"

#include <dlfcn.h>

#include <stdexcept>

namespace bathsim {

// The only place that loads libraries, and so the only one that Windows (Stage 3d) changes.
ControllerLibrary::ControllerLibrary(const std::string& path) {
    void* handle = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!handle) throw std::runtime_error(std::string("can't load controller: ") + dlerror());
    using Entry = const ControllerApi* (*)();
    auto entry = reinterpret_cast<Entry>(dlsym(handle, "bathsim_controller"));
    if (!entry) {
        dlclose(handle);
        throw std::runtime_error(path + " has no BATHSIM_CONTROLLER(...) line");
    }
    api_ = entry();
    if (api_->version != kControllerApiVersion) {
        throw std::runtime_error(path + " was compiled for another version of controller.hpp");
    }
}

CompiledController::CompiledController(const ControllerLibrary& library,
                                       const std::vector<double>& params)
    : api_(library.api()) {
    if (static_cast<int>(params.size()) != api_.n_params) {
        throw std::invalid_argument(std::string(api_.name) + " takes " +
                                    std::to_string(api_.n_params) + " parameters, got " +
                                    std::to_string(params.size()));
    }
    self_ = api_.create(params.data());
}

CompiledController::~CompiledController() { api_.destroy(self_); }

}  // namespace bathsim
