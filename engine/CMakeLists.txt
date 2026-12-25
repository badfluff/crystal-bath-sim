cmake_minimum_required(VERSION 3.18)
project(bathsim_engine LANGUAGES CXX)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
option(BATHSIM_WERROR "Treat compiler warnings as errors" OFF)

find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module)
find_package(nanobind CONFIG REQUIRED)

# Everything except the Python bindings.
file(GLOB models CONFIGURE_DEPENDS src/models/*.cpp)
add_library(core STATIC
  src/analysis.cpp src/controller_library.cpp src/heater.cpp src/loop.cpp src/models.cpp
  src/open_loop.cpp src/sensor.cpp src/solvers.cpp ${models})
set_target_properties(core PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_include_directories(core PUBLIC include src)
target_link_libraries(core PUBLIC ${CMAKE_DL_LIBS})
# No fused multiply-add: results would then depend on the processor.
target_compile_options(core PUBLIC -ffp-contract=off)
target_compile_options(core PRIVATE -Wall -Wextra $<$<BOOL:${BATHSIM_WERROR}>:-Werror>)

nanobind_add_module(_engine NB_STATIC src/bindings.cpp)
target_link_libraries(_engine PRIVATE core)

install(TARGETS _engine DESTINATION bathsim_engine)
install(DIRECTORY include/ DESTINATION bathsim_engine/include)

# The built-in controllers. Each file becomes its own small library, like a user's controller.
file(GLOB controllers CONFIGURE_DEPENDS controllers/*.cpp)
foreach(source ${controllers})
  get_filename_component(name ${source} NAME_WE)
  add_library(${name} MODULE ${source})
  set_target_properties(${name} PROPERTIES PREFIX "" CXX_VISIBILITY_PRESET hidden)
  target_include_directories(${name} PRIVATE include)
  target_compile_options(${name} PRIVATE
    -ffp-contract=off -Wall -Wextra $<$<BOOL:${BATHSIM_WERROR}>:-Werror>)
  install(TARGETS ${name} DESTINATION bathsim_engine/controllers)
endforeach()
