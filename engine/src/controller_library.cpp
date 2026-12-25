#include "controller_library.hpp"

#ifdef _WIN32
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <filesystem>
#include <system_error>
#else
#include <dlfcn.h>
#endif

#include <stdexcept>

namespace bathsim {

namespace {

// The only place that differs between Windows and Linux: open a library, find a function, close.
#ifdef _WIN32

void* open_library(const std::string& path) {
    // Python passes UTF-8, and Windows wants UTF-16.
    void* handle = LoadLibraryW(std::filesystem::u8path(path).c_str());
    if (!handle) {
        const int code = static_cast<int>(GetLastError());
        throw std::runtime_error("can't load controller: " + path + ": " +
                                 std::system_category().message(code));
    }
    return handle;
}

void* find_function(void* handle, const char* name) {
    return reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(handle), name));
}

void close_library(void* handle) { FreeLibrary(static_cast<HMODULE>(handle)); }

#else

void* open_library(const std::string& path) {
    void* handle = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!handle) throw std::runtime_error(std::string("can't load controller: ") + dlerror());
    return handle;
}

void* find_function(void* handle, const char* name) { return dlsym(handle, name); }

void close_library(void* handle) { dlclose(handle); }

#endif

}  // namespace

ControllerLibrary::ControllerLibrary(const std::string& path) {
    void* handle = open_library(path);
    using Entry = const ControllerApi* (*)();
    auto entry = reinterpret_cast<Entry>(find_function(handle, "bathsim_controller"));
    if (!entry) {
        close_library(handle);
        throw std::runtime_error(path + " has no BATHSIM_CONTROLLER(...) line");
    }
    api_ = entry();
    if (api_->version != kControllerApiVersion) {
        throw std::runtime_error(path + " was compiled for another version of controller.hpp");
    }
}

Controller::Controller(const ControllerLibrary& library, const std::vector<double>& params)
    : api_(library.api()) {
    if (static_cast<int>(params.size()) != api_.n_params) {
        throw std::invalid_argument(std::string(api_.name) + " takes " +
                                    std::to_string(api_.n_params) + " parameters, got " +
                                    std::to_string(params.size()));
    }
    self_ = api_.create(params.data());
}

Controller::~Controller() { api_.destroy(self_); }

}  // namespace bathsim
