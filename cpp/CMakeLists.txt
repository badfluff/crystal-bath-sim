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
add_library(core STATIC
  src/controller_library.cpp src/loop.cpp src/models.cpp src/solvers.cpp)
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
