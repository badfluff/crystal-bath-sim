# Numerics: how the simulator integrates, and how we know it's right

## The problem being solved

Every continuous model is a system of ordinary differential equations `dx/dt = f(t, x, u, env)`. The heater input `u` is piecewise constant (it jumps when the controller or PWM changes it), and so is the environment. The simulator has to march `x` forward in time accurately and cheaply.

## Splitting time at every change

Explicit solvers assume `f` is smooth across a step. A heater switching on halfway through a step breaks that assumption and silently costs accuracy (a fourth-order method degrades to first order at the jump). So the runner builds a list of **segment boundaries**: every input change, every *delayed* input change (`t_change + θ`), every environment change and every record time. Within one segment, `u` and `env` are constant, and the solver integrates a perfectly smooth problem.

Values for a segment are looked up at its **midpoint**. Breakpoints such as `t + θ` are computed in floating point; looking up exactly at a boundary could land a hair on the wrong side and use the previous value. The midpoint is always safely inside.

## The solvers

| Solver | Order | Step | Use |
|---|---|---|---|
| `euler` | 1 | fixed, `max_step_s` | Baseline only; shows why higher order matters |
| `rk4` | 4 | fixed, `max_step_s` (default 1 s) | Default |
| `scipy` | adaptive (LSODA) | adaptive, tolerance 1e-9 | Reference answer in tests; slow |

Fixed-step solvers split each segment into the fewest **equal** substeps no longer than `max_step_s`, so they land exactly on the segment end.

**Classic RK4** evaluates the slope four times per step: at the start, twice at the midpoint, and at the end. It combines them as `x + h/6·(k1 + 2k2 + 2k3 + k4)`. Its error per unit time scales as `h⁴`.

**Stability vs. accuracy.** For a linear system, RK4 is stable as long as `h·|λ| ≲ 2.8` for every eigenvalue `λ`. The fastest time constant in our models is the probe at about 10 s (`|λ| = 0.1/s`), so RK4 stays stable up to about 28 s. Accuracy is the tighter limit. At `h = 1 s`, errors are far below the sensor's 0.0625 °C resolution (see below).

## Validation: what each test proves

| Test | What it shows |
|---|---|
| RK4 vs. closed form on `theoretical_1node` (10 h, error < 1e-6 °C) | The solver and runner are correct on a problem with a known answer |
| Convergence order (halving `h`: Euler error ÷ about 2, RK4 error ÷ about 16) | The implementation really is first/fourth order, which catches subtle bugs a single comparison can miss |
| Piecewise input off the record grid, and a room-temperature step | Segment splitting handles discontinuities exactly |
| Delayed lag: output exactly unchanged until `θ`, then the exact first-order curve | The delay line is exact |
| Energy conservation (4-node and 3-node) | The physics equations don't create or destroy heat |
| RK4 vs. `expm` (exact linear solution) over 2 h, < 1e-6 °C | The physics model integrates correctly at realistic step sizes |
| RK4 vs. SciPy with nonlinear radiation and evaporation, < 1e-4 °C | Accuracy holds when the model is nonlinear |
| Swap test: every solver × every model vs. SciPy | Models and solvers are truly interchangeable |
| Golden replays of sessions 5 and 4 | The data-driven model reproduces real hardware runs to about 0.03 °C RMS |

One case needed special handling: the "tote limit" test drives the 4-node model toward a tote with no heat capacity (a 1e-4 s time constant). That is extremely **stiff**: explicit solvers would need microsecond steps, and SciPy's LSODA took 64 s. Since the model is linear there, the test propagates it exactly with the matrix exponential instead.

## Speed baseline (plain Python, Stage 1)

Measured with `scripts/benchmark.py` on the development container. Input: 20 min at 180 W, then 25 W, recorded every 1 s. These are the numbers Stage 5 will improve on.

| Model | Solver | max_step | 2 h run | 72 h run |
|---|---|---|---|---|
| theoretical_1node | rk4 | 1 s | 0.15 s | 5.0 s |
| empirical_sopdt | rk4 | 1 s | 0.09 s | 4.4 s |
| theoretical_4node | rk4 | 1 s | 0.20 s | 6.9 s |
| theoretical_4node | rk4 | 0.25 s | 0.63 s | 19.4 s |
| theoretical_4node | euler | 1 s | 0.07 s | 2.4 s |

Most of the time is Python call overhead (about 10–25 µs per RK4 step), not arithmetic. That's why Stage 5 plans a Numba-compiled step and an exact zero-order-hold integrator for the linear models.

## Figures

- `figures/stage1_open_loop.png`: three models from rest, 180 W for 20 min, then off.
- `figures/stage1_4node_states.png`: every state of `theoretical_4node` for the same input. The plate leads, the water and probe follow, and the tote warms slowly.
- `figures/stage1_session5_replay.png`: real session 5 vs. `empirical_sopdt` (RMS 0.028 °C) and the uncalibrated `theoretical_4node` (RMS 0.98 °C, lower peak). The physics model needs calibration in Stage 4.
