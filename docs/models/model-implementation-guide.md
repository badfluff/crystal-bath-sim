# Bath model implementation guide (for an implementing agent)

*Version 3, 24 Dec 2026 (v2 added `empirical_sopdt_measured_tote`; v3 adds ensemble sampling ranges and the identifiability rule for fits). Audience: an AI coding agent implementing the plant models of the `bathsim` simulator. Background and reasoning live in the companion docs; this file is the spec. Where this file and the background docs disagree, this file wins. Where this file and the roadmap's interface definitions (roadmap §4.2, §5) disagree on a signature, the roadmap wins; adapt the signatures and keep the behavior.*

Read first, in this order:
1. `docs/plan/crystal-bath-simulator-roadmap.md` §4 (interfaces, package layout) and §5 (public API).
2. `docs/models/model-A-theoretical.md` (physics, assumptions, parameter derivations).
3. `docs/models/model-B-data-driven.md` and `docs/models/model-B-rough-constants.md` (empirical models, fitted numbers).

---

## 0. Scope

Implement **eight named models** in `bathsim/models/`, register them, and give each a test suite. Also implement the shared pieces they need: the parameter-set files, the input-delay contract, and a fitting entry point for the empirical models.

| Registry name | Family | Kind | States | One-line purpose |
|---|---|---|---|---|
| `theoretical_4node` | Physics | Continuous | plate, water, probe, tote air | **Default physics model.** Full lumped energy balance for the beaker-on-hot-plate-inside-a-closed-tote setup |
| `theoretical_3node` | Physics | Continuous | plate, water, probe | Same, but the beaker sees the room directly (no tote). For an open-bench setup or to measure how much the tote matters |
| `theoretical_1node` | Physics | Continuous | water | Teaching and test baseline: one heat capacity, one loss resistance, heater straight into the water. Has a closed-form solution |
| `empirical_fopdt` | Data-driven | Continuous + delay | 1 | First-order-plus-dead-time fit. Kept because classic tuning rules use it; known to fit this plant poorly |
| `empirical_sopdt` | Data-driven | Continuous + delay | 2 | **Default data-driven model until tote-air data exists.** Two lags (plate, water) plus a short delay, fitted to logs. Ships with constants from session 5. Short-horizon: trustworthy for about 1 h open loop, or inside a feedback loop |
| `empirical_sopdt_measured_tote` | Data-driven | Continuous + delay | 2 (measured mode) or 3 (modeled mode) | `empirical_sopdt` with the **measured tote-air temperature as a second input**, plus a companion tote model for forward simulation. **Becomes the default data-driven model once Tests 1 and 2 provide tote-air logs** |
| `empirical_sopdt_tote` | Data-driven | Continuous + delay | 3 | `empirical_sopdt` plus a third slow state for the tote air drifting toward room. Unfitted until tote-air data exists |
| `empirical_arx` | Data-driven | Discrete | n_a + n_b history | Black-box difference equation fitted by linear least squares. Optional; implement last |

**Models vs. parameter sets.** A *model* is code (equations). A *parameter set* is a TOML file of numbers for one model (`configs/models/<model>__<set>.toml`). Calibrating `theoretical_4node` against data produces a new parameter set such as `theoretical_4node__fit_2027-01-05.toml`, not a new model. The GUI lists both levels: model, then parameter set.

---

## 1. Shared conventions (apply to every model)

### 1.1 Units and naming
- SI units except temperatures in °C. Time in seconds.
- Every parameter name ends with its unit: `_W`, `_s`, `_J_per_K`, `_K_per_W`, `_W_per_K`, `_C`, `_L`, `_m2`, `_W_per_kPa`. Dimensionless parameters have no suffix (`eps`).
- State and output names use the vocabulary `T_plate`, `T_water`, `T_probe`, `T_tote`, `T_room`. Empirical internal states are `x1`, `x2`, `x3`.

### 1.2 Inputs
- `u_heater_W`: heater power in watts, already converted from duty by the actuator (`P_rated_W × duty` for the averaged actuator, or `P_rated_W × on` for exact PWM). Models never see duty.
- `env`: external conditions at time t. Models read `env.T_room` (°C), `env.stirrer_on` (bool) and, only for `empirical_sopdt_measured_tote` in measured mode, `env.T_tote` (°C: the logged tote-air temperature during a replay, interpolated linearly; `None` when no log is attached). If the roadmap's `env` is a callable or carries more fields, adapt; do not let a model read anything else from the world.
- **Dead time:** a model with pure delay sets the class attribute or param-derived property `input_delay_s`. The **run loop** keeps the FIFO and passes the delayed watts as `u_heater_W`. Models must never implement their own delay buffer. Before t = `input_delay_s`, the run loop supplies the `u_before_start_W` value from `InitialConditions` (default 0 W, or the steady-state watts when starting "at steady state").

### 1.3 Outputs
`outputs(x, params)` returns a dict. Required for every model: `T_probe`. Also return everything below that the model knows:

| Key | Meaning |
|---|---|
| `T_probe` | Temperature the probe reports, before quantization and noise (those belong to the sensor block) |
| `T_water` | Bulk water temperature ("truth" for metrics) |
| `T_plate`, `T_tote` | Internal temperatures, where modeled |
| `P_loss_W` | Total heat leaving the water (all paths), where modeled |
| `P_into_water_W` | Heat entering the water from the plate, where modeled |

Empirical models return only `T_probe` (and `T_water = T_probe` is **not** allowed; leave it out).

### 1.4 Parameters
- Each model has a `Params` dataclass. Every field uses the roadmap's `Param` metadata: default, unit, min, max, log-scale flag, one-line doc, and **`source`** (free text: "first principles, see model-A §4", "fit session_5 2026-12-21", "measured: weighed water").
- Derived quantities (for example `C_water_J_per_K` from volume) are properties, not fields, so the GUI can't set them inconsistently.
- `validate()` must flag: any value outside [min, max]; any resistance, capacity or time constant ≤ 0; `theta_s` larger than 600 s.

### 1.5 Initial conditions
`initial_state(params, init)` supports three modes from `InitialConditions`:

| Mode | Meaning | Required fields |
|---|---|---|
| `"rest"` | Everything at room temperature, heater has been off for a long time | `T_room` |
| `"steady"` | Steady state holding a given probe temperature with constant heater power | `T_probe`, `T_room`. The model solves for the watts (via `hold_power`) and the matching state |
| `"explicit"` | Caller gives the state vector by name | dict of state name → value; missing names are an error |

Each model must implement `"rest"` and `"explicit"`. `"steady"` is required for every model that implements `hold_power`.

### 1.6 Optional capabilities

| Capability | Who implements it | Contract |
|---|---|---|
| `linearize(x_op, params) -> (A, B, C, D)` | All continuous models | Inputs ordered `[u_heater_W, T_room, P_stir_W]` (empirical models: `[u_heater_W, T_room]`), output `T_probe`. Exact for linear models. Delay is **not** included; it is reported by `input_delay_s` |
| `hold_power(T_probe, T_room, params) -> W` | All continuous models | Steady-state heater watts that hold the probe at `T_probe`. Used for feedforward and for `"steady"` init. Must agree with a long simulation to 0.01 W |
| `numba_derivatives()` | Physics models (Stage 5) | Return an `@njit` function with the same math. Keep plain-float arithmetic in `derivatives` so this is a copy, not a rewrite |

### 1.7 Registration
Each model module registers itself with the model registry under the names in §0, with a one-sentence description (use the "one-line purpose" column). `theoretical_3node` may be the same class as `theoretical_4node` with `include_tote=False` fixed; it must still appear as its own registry entry with its own default parameter set.

---

## 2. Physics models

### 2.1 `theoretical_4node`

**What it represents.** A 1 L lidded glass beaker of stirred water on a 180 W hot plate, both inside a closed plastic tote in a room. Heat path: heater → plate → water → tote air → room, plus a direct plate → tote air leak. The probe is a stainless DS18B20 lagging the water.

**States:** `("T_plate", "T_water", "T_probe", "T_tote")`.

**Equations** (°C, W, J/K, K/W):

```
P_stir   = P_stir_W if env.stirrer_on else 0
Q_pw     = (T_plate − T_water) / R_plate_water_K_per_W
Q_pt     = (T_plate − T_tote)  / R_plate_tote_K_per_W
Q_wt     = (T_water − T_tote)  / R_water_tote_K_per_W
Q_rad    = eps · 5.670e-8 · A_rad_m2 · ((T_water+273.15)^4 − (T_tote+273.15)^4)   if radiation == "explicit" else 0
Q_evap   = k_evap_W_per_kPa · (p_sat_kPa(T_water) − rh_surround · p_sat_kPa(T_tote))
Q_tr     = (T_tote − env.T_room) / R_tote_room_K_per_W

C_plate · dT_plate/dt = u_heater_W − Q_pw − Q_pt
C_water · dT_water/dt = Q_pw − Q_wt − Q_rad − Q_evap + P_stir
tau_probe · dT_probe/dt = T_water − T_probe
C_tote  · dT_tote/dt  = Q_wt + Q_rad + Q_evap + Q_pt − Q_tr
```

`p_sat_kPa(T) = 0.61094 · exp(17.625·T / (T + 243.04))` (Magnus formula, kPa, T in °C).

Evaporation is driven by the vapor-pressure *difference* between the water surface and the surrounding air, so it vanishes when the water is at the tote-air temperature and the air is saturated (`rh_surround = 1`, the default: a closed tote holding a warm beaker of water is humid). With `rh_surround < 1`, the water settles slightly *below* its surroundings at equilibrium. That is the real wet-bulb effect, small with a lid on.

Energy bookkeeping: the evaporated heat condenses inside the tote, so it reappears in the tote equation. Nothing else leaves the system except `Q_tr`.

**Parameters** (defaults are first-principles estimates from model-A §4; ranges are the GUI slider limits):

| Name | Default | Min | Max | Doc |
|---|---|---|---|---|
| `V_water_L` | 1.0 | 0.2 | 2.0 | Liquid volume |
| `rho_liquid_kg_per_L` | 1.0 | 0.9 | 1.6 | Density (salt solutions are denser) |
| `c_liquid_J_per_kgK` | 4186 | 2500 | 4200 | Specific heat (salt solutions are lower) |
| `C_beaker_J_per_K` | 210 | 0 | 600 | Glass beaker + stir bar |
| `C_plate_J_per_K` | 500 | 100 | 2000 | Plate top + element |
| `C_tote_J_per_K` | 3000 | 500 | 20000 | Tote air + inner walls + hot plate base |
| `R_plate_water_K_per_W` | 0.4 | 0.05 | 2.0 | Plate → glass bottom → water |
| `R_plate_tote_K_per_W` | 3.0 | 0.5 | 20 | Plate rim/housing → tote air |
| `R_water_tote_K_per_W` | 2.0 | 0.5 | 10 | Beaker walls + lid → tote air (includes linearized radiation unless `radiation="explicit"`) |
| `R_tote_room_K_per_W` | 0.4 | 0.05 | 3.0 | Tote walls → room |
| `tau_probe_s` | 10 | 0.5 | 60 | Probe thermal lag |
| `P_stir_W` | 2.0 | 0 | 10 | Stirrer heat reaching the water |
| `k_evap_W_per_kPa` | 0.02 | 0 | 3.0 | Evaporation. Lidded ≈ 0.02; open beaker ≈ 1 to 2 (rough) |
| `rh_surround` | 1.0 | 0 | 1 | Relative humidity of the air the beaker sees (tote air, or room for `theoretical_3node`). 1.0 = saturated closed tote |
| `eps` | 0.9 | 0 | 1 | Emissivity (only used when `radiation="explicit"`) |
| `A_rad_m2` | 0.047 | 0 | 0.2 | Radiating area, beaker side + top |

Derived: `C_water_J_per_K = V_water_L · rho · c_liquid + C_beaker_J_per_K` (default 4396).

**Options** (part of `Params`, shown as dropdowns): `radiation ∈ {"lumped", "explicit"}` (default `"lumped"`), `include_tote` (fixed `True` for this registry name).

**Known calibration hint (do not apply silently):** the rough data fit (model-B-rough-constants §6) says total losses are about 0.78 W/K, versus about 0.66 W/K from these defaults, probably through the plate housing. Ship the first-principles defaults as `theoretical_4node__first_principles.toml`. A calibrated set comes later from `fit()`.

**Capabilities:** `linearize` (exact when `radiation="lumped"` and `k_evap = 0`; otherwise linearize Q_rad and Q_evap about `x_op`), `hold_power`, later `numba_derivatives`.

`hold_power` for this model: set all derivatives to zero and solve the linear system for `u_heater_W` with `T_probe = T_water = target`. With evaporation or explicit radiation, use a 1-D root find on `u_heater_W`.

**Tests (must pass):**
1. *Energy conservation.* Set `R_tote_room = 1e9`. Heat at 100 W for 600 s. The sum of `C_i · ΔT_i` over all four nodes equals 100 × 600 J ± 0.1 %, plus stirrer energy.
2. *Decay to room.* Start at 60/55/55/35 °C, heater off, stirrer off, room 20 °C, default `rh_surround = 1` (with the default `k_evap`, not zero). After 48 h every state is within 0.05 °C of 20 and no state ever goes below 20 − 1e-6.
3. *Steady state.* `hold_power(50, 20)` applied as constant input from `"steady"` init keeps `T_probe` within 0.001 °C of 50 for 10 h.
4. *Linearization.* With lumped radiation and `k_evap = 0`, RK4 at dt = 0.1 s matches `expm(A·t)` propagation to 1e-6 °C over 2 h of a step input.
5. *Order of magnitude vs. data* (sanity, loose): from `"rest"` at 20.6 °C, 180 W for 12 min gives a final heating rate between 1.5 and 2.6 °C/min, and the slow eigenvalue of `A` corresponds to a time constant between 1 and 4 h. (Reference values with the defaults: time constants of about 10 s, 160 s, 15 min and 2.3 h; rate about 1.8 °C/min.)

### 2.1a Plausible sampling ranges (for the Stage 5 model ensemble)

The project's goal is a **robust controller**, not a perfectly calibrated simulator (roadmap §3a). Many physics parameters can't be pinned down without much harder testing, so the physics models are used as an **ensemble**: Stage 5 draws parameter sets from the ranges below, replays sessions 4 and 5 (and later Tests 1 and 2), keeps the draws under about 0.3 °C RMS, and scores controllers on the worst member.

These ranges are narrower than the `Param` slider limits: they are what's physically plausible for *this* setup. Store them as `sample_range` (and `sample_dist`) in each `Param`'s metadata so the ensemble code reads them from the model.

| Param | Range | Distribution | Basis |
|---|---|---|---|
| `V_water_L` | measured ± 2 % (1.00 ± 0.02 until weighed) | uniform | Scale (Test 0) |
| `c_liquid_J_per_kgK`, `rho_liquid_kg_per_L` | fixed for water | none | Handbook; salt solutions get their own values |
| `C_beaker_J_per_K` | 150 to 300 | uniform | Glass mass 0.2 to 0.35 kg |
| `P_rated_W` (actuator) | measured ± 3 %; 165 to 190 if not metered | uniform | Plug-in meter (Test 0) |
| `tau_plate_s` = `C_plate · R_plate_water` | 150 to 220 | uniform | Session 5: τ₁ = 167 s (SOPDT) and about 195 s (4-node fit) |
| `C_plate_J_per_K` | 300 to 900 | log-uniform | Not identifiable on its own; sample it, then set `R_plate_water = tau_plate_s / C_plate` |
| `R_plate_tote_K_per_W` | 3 to 25 | log-uniform | 4-node fit to session 5 gives about 17.5; first-principles 3 |
| `R_water_tote_K_per_W` | 0.8 to 2.5 | log-uniform | 4-node fit about 0.95; first-principles 2.0 |
| `R_tote_room_K_per_W` | 0.2 to 0.8 | log-uniform | Tote surface and natural convection (model-A §4) |
| `C_tote_J_per_K` | 1500 to 15000 | log-uniform | Unknown until the tote sensor exists; spans the light and heavy cases in `tote-air-effect.md` |
| `tau_probe_s` | 5 to 20 | uniform | Dunk test (Test 0) will narrow it |
| `P_stir_W` | 0 to 4 | uniform | Test 1a baseline will narrow it |
| `k_evap_W_per_kPa` | lidded: 0.01 to 0.15 | log-uniform | Lewis-relation estimate; open beaker would be 0.7 to 1.4. The Test 2 weighing measures it directly |
| `rh_surround` | 0.9 to 1.0 | uniform | Closed, humid tote |

Sample `tau_plate_s` rather than `R_plate_water` directly, so draws respect the one plate combination the data actually constrain. As Tests 0 to 2 come in, replace each range with its measured value ± its measurement error. Measured quantities (water mass, heater watts, `k_evap`) are never fitted.

### 2.2 `theoretical_3node`

**What it represents.** The same beaker and plate on an open bench. No tote: the beaker and plate lose heat to the room directly.

**States:** `("T_plate", "T_water", "T_probe")`.

**Equations:** §2.1 with `T_tote` replaced by `env.T_room` everywhere and the tote equation removed. `R_plate_tote` and `R_water_tote` are renamed `R_plate_room_K_per_W` and `R_water_room_K_per_W` (same defaults). `C_tote_J_per_K` and `R_tote_room_K_per_W` are absent.

**Tests:** 1 to 4 from §2.1 adapted (energy test: set both room resistances to 1e9). Plus: *tote limit*: `theoretical_4node` with `R_tote_room = 1e-4` and `C_tote = 1` matches `theoretical_3node` to 0.01 °C over a 2 h step.

### 2.3 `theoretical_1node`

**What it represents.** The simplest possible bath: all heat capacity in the water, heater power straight into it, one loss resistance to the room, probe reads the water exactly. Not realistic (no lag), but it has an exact solution, so it validates solvers.

**States:** `("T_water",)`. `T_probe = T_water`.

```
C_water · dT_water/dt = u_heater_W − (T_water − env.T_room) / R_water_room_K_per_W
```

**Parameters:** `C_water_J_per_K` (default 4400, min 500, max 20000), `R_water_room_K_per_W` (default 1.28, min 0.1, max 10).

**Tests:** for constant input P from T0, `T(t) = T_room + P·R + (T0 − T_room − P·R)·exp(−t / (R·C))`. RK4 at dt = 1 s matches to 1e-6 °C over 10 h; Euler at dt = 1 s matches to 0.01 °C. This model is the reference for the solver test suite.

---

## 3. Data-driven models

All three continuous empirical models are **chains of first-order lags in deviation from room temperature**, driven by delayed heater watts:

```
inp = K_K_per_W · u_heater_W(t − theta_s)          # delay applied by the run loop
x1' = (inp − x1) / tau1_s
x2' = (x1 − x2) / tau2_s                            # SOPDT and up
x3' = ...                                           # see §3.3
T_probe = env.T_room + x_last                       # (§3.3 differs)
```

`input_delay_s = theta_s`. State meaning is "degrees above room contributed by this stage". These states are not physical temperatures; do not name them as if they were.

`hold_power(T_probe, T_room) = (T_probe − T_room) / K_K_per_W` for FOPDT and SOPDT.

`"steady"` init: all `x_i = T_probe − T_room`, and `u_before_start_W = hold_power(...)`.

### 3.1 `empirical_fopdt`

**What it represents.** The textbook first-order-plus-dead-time process model. One lag, one delay, one gain.

**States:** `("x1",)`.

| Name | Default | Min | Max | Source |
|---|---|---|---|---|
| `K_K_per_W` | 1.552 | 0.2 | 5 | fit session_5, 2026-12-21 |
| `tau1_s` | 8205 | 100 | 50000 | fit session_5 |
| `theta_s` | 120 | 0 | 600 | fit session_5 |

**Note to include in its registry description:** "Fits this plant poorly (RMS 0.58 °C on session 5). Use for comparison with tuning rules, not for controller design."

**Tests:** step response matches `K·P·(1 − exp(−(t−θ)/τ))` for t > θ and exactly 0 before θ, to 1e-6 °C (this also tests the run loop's delay FIFO).

### 3.2 `empirical_sopdt` (default data-driven model until tote-air data exists)

**What it represents.** Second-order-plus-dead-time: a fast lag (the hot plate charging up, about 3 min), a slow lag (the water heating against its losses, about 1.8 h), and a short delay (probe + conversion, about 10 s). Found from the data with no physical assumptions beyond linearity.

**States:** `("x1", "x2")`. `T_probe = env.T_room + x2`.

| Name | Default | Min | Max | Source |
|---|---|---|---|---|
| `K_K_per_W` | 1.278 | 0.2 | 5 | fit session_5, 2026-12-21 |
| `tau1_s` | 167.3 | 5 | 3000 | fit session_5 |
| `tau2_s` | 6368 | 500 | 50000 | fit session_5 |
| `theta_s` | 10 | 0 | 600 | grid search session_5 |

Ship as `configs/models/empirical_sopdt__session5_2026-12-21.toml`.

**Golden regression test (important).** Load `data/logs/session_5.csv` with `load_log`; resample to 1 s (temperature: linear interpolation; duty: previous-value hold); watts = duty × 180; `"rest"` init with `T_room = 20.62`; run open-loop `replay` with the averaged actuator and **no** sensor quantization. Required: RMS error ≤ 0.03 °C, max error ≤ 0.15 °C, simulated peak within 0.1 °C of 54.88 °C. (The reference implementation in `research/analysis/fit.py` gets 0.025 / 0.11 / 54.85 using exact first-order discretization per 1 s step.)

**Second regression test.** `data/logs/session_4.csv`, `"explicit"` init with `x2 = 50.63 − 23.57`, `x1 = 37.61`, `T_room = 23.57`: RMS ≤ 0.035 °C.

### 3.3 `empirical_sopdt_tote`

**What it represents.** `empirical_sopdt` plus the slow warming of the tote air. When the bath is held hot for hours, the air around the beaker warms up, so the bath's "effective room" drifts upward. The data hint at this (session 4 fits best with an "effective room" of 23.6 °C while the room was probably about 20 °C), but there's no tote-air log to fit it yet.

**States:** `("x1", "x2", "x3")`, where `x3` is the tote air's rise above room.

```
x1' = (K · u_heater_W(t − θ) − x1) / tau1_s
x2' = (x1 + x3 − x2) / tau2_s            # water stage sees room + tote rise
x3' = (alpha · x2 − x3) / tau3_s         # tote warms toward a fraction alpha of the water rise
T_probe = env.T_room + x2
outputs also: T_tote_est = env.T_room + x3
```

| Name | Default | Min | Max | Source |
|---|---|---|---|---|
| `K_K_per_W` | 1.278 | 0.2 | 5 | copied from empirical_sopdt |
| `tau1_s` | 167.3 | 5 | 3000 | copied |
| `tau2_s` | 6368 | 500 | 50000 | copied |
| `theta_s` | 10 | 0 | 600 | copied |
| `alpha` | 0.0 | 0 | 0.9 | **unfitted**; 0 makes this identical to `empirical_sopdt` |
| `tau3_s` | 1800 | 60 | 50000 | **unfitted** guess (tote time constant, model-A §4) |

With `alpha > 0`, the steady-state gain becomes `K / (1 − alpha)`; when this model is fitted, `K` must be refitted jointly. `hold_power = (T_probe − T_room)·(1 − alpha) / K`.

**Tests:** with `alpha = 0` it matches `empirical_sopdt` exactly (1e-9 °C). With `alpha = 0.3`, the 48 h steady state matches `hold_power`. Fit tests wait for tote-air data.

### 3.4 `empirical_sopdt_measured_tote`

**What it represents.** The bath loses heat to the air inside the tote, and that air warms up over tens of minutes to hours. `empirical_sopdt` can't see that, so it drifts by several degrees over long runs (see `docs/models/tote-air-effect.md`: up to about 4.8 °C after 10 h in simulation, with hold power about 20 % off). This model treats the tote-air temperature as a **second input**, measured by the tote DS18B20. That makes the tote a measured disturbance instead of a hidden state, so the model can be fitted from short runs. For forward simulation (no log to replay), a small companion model predicts the tote air from the water temperature and heater power.

**Modes** (a `Params` dropdown, `tote_source`):

| Mode | Tote air comes from | States | Use for |
|---|---|---|---|
| `"measured"` | `env.T_tote` (logged trace) | `("x1", "x2")` | Replaying real logs; fitting the water part |
| `"modeled"` (default for simulation) | Companion model state `x3` | `("x1", "x2", "x3")` | Any simulation without a logged tote trace (sweeps, GUI, multi-day recipes) |

`validate()` must report an error if `tote_source="measured"` and the scenario has no tote-air trace.

**Equations** (all states are degrees above room):

```
inp   = K_K_per_W · u_heater_W(t − theta_s)             # delay from the run loop
r     = env.T_tote − env.T_room     if tote_source == "measured"
        x3                          if tote_source == "modeled"
x1'   = (inp − x1) / tau1_s                             # plate stage
x2'   = (x1 + beta · r − x2) / tau2_s                   # water stage, losing heat to tote air rather than room
x3'   = (gamma · x2 + delta_K_per_W · u_heater_W − x3) / tau_tote_s   # companion tote model (modeled mode only)
T_probe = env.T_room + x2
outputs: T_probe; T_tote_est = env.T_room + r
```

`beta` ≈ 1 means the water "sees" the tote air as its surroundings. `gamma` is how much the tote warms per degree of water rise; `delta` is the direct leak from the hot plate into the tote air. The companion uses undelayed watts (the plate leaks heat into the tote without going through the probe).

**Parameters.** No real tote-air data exists yet, so the defaults are **placeholders from the simulation study** (`research/analysis/tote2.py`), not fits. Each one's `source` must say so.

| Name | Default | Min | Max | Source |
|---|---|---|---|---|
| `K_K_per_W` | 1.10 | 0.2 | 5 | placeholder (simulation study) |
| `tau1_s` | 163 | 5 | 3000 | placeholder; matches the session 5 fit |
| `tau2_s` | 5960 | 500 | 50000 | placeholder (simulation study) |
| `theta_s` | 10 | 0 | 600 | session 5 fit |
| `beta` | 1.0 | 0 | 1.5 | placeholder (simulation study: 1.07) |
| `gamma` | 0.25 | 0 | 0.9 | placeholder (model-A estimate: tote 5 to 10 °C above room at 50 °C) |
| `delta_K_per_W` | 0.0 | 0 | 0.5 | placeholder |
| `tau_tote_s` | 1800 | 60 | 50000 | placeholder (model-A §4) |
| `tote_source` | `"modeled"` | | | `"measured"` or `"modeled"` |

Ship as `configs/models/empirical_sopdt_measured_tote__placeholder.toml`, clearly labeled as unfitted. Fitted sets come from Tests 1 and 2.

**`hold_power`** (modeled mode; in measured mode use the current measured tote rise `r`):

```
modeled:  x2 = T_probe − T_room;   u = x2 · (1 − beta·gamma) / (K + beta·delta)
measured: u = (x2 − beta · r) / K
```

`validate()` must reject `beta · gamma ≥ 1` (the steady state would not exist).

**`"steady"` init:** modeled mode: `x2 = T_probe − T_room`, `u = hold_power`, `x3 = gamma·x2 + delta·u`, `x1 = K·u`. Measured mode: `x2 = T_probe − T_room`, `x1 = x2 − beta·r` (r from the trace at t0), `u_before_start_W = x1 / K`.

**`linearize`:** inputs `[u_heater_W, T_room]` in modeled mode; `[u_heater_W, T_room, T_tote]` in measured mode. Exact (the model is linear).

**Fitting (two steps, then joint):**
1. *Water part,* measured mode: fit `K, tau1_s, tau2_s, beta` (θ by grid) by simulation error on `T_probe`, driving the model with logged watts **and the logged tote trace**. Short runs (Test 1) are enough.
2. *Companion,* fit `gamma, delta_K_per_W, tau_tote_s` by simulation error on `T_tote`, driving `x3` with the **logged** water rise and logged watts.
3. *Joint check,* modeled mode: simulate both together from the logged watts only and report `T_probe` error on a run not used in steps 1 and 2 (Test 2 or Test 3). Optionally refine all parameters jointly on that run, with the step 1 and 2 values as the starting point.

`fit()` (§5) needs one addition for this: `targets: list[str]` (default `["T_probe"]`) so step 2 can fit against `T_tote`, plus support for logged inputs beyond heater watts (`MeasuredRun` must carry `T_tote` and `T_room` columns when present).

**Tests:**
1. *Reduces to SOPDT:* measured mode with `env.T_tote ≡ env.T_room` gives exactly the same output as `empirical_sopdt` with the same K, τ₁, τ₂, θ (1e-9 °C). The same holds in modeled mode with `gamma = delta = 0`.
2. *Steady state:* modeled mode with `hold_power(50, 20)` as constant input from `"steady"` init stays within 0.001 °C of 50 for 48 h.
3. *Synthetic identifiability (the key test):* generate data with `theoretical_4node` using `C_tote_J_per_K = 12000` (slow tote), driven by session 5's logged watts. Fit step 1 on that 1 h of synthetic `T_probe` + `T_tote`. Then predict a 10 h run (20 min at 180 W, then constant hold watts) in measured mode: RMS ≤ 0.3 °C (reference: 0.175 °C in `research/analysis/tote2.py`). `empirical_sopdt` fitted the same way must do worse than 3 °C max on the same test. That confirms the test actually exercises the tote.
4. *validate():* rejects measured mode with no trace, and rejects `beta·gamma ≥ 1`.

**Acceptance on real data (after Tests 1 and 2):** fitted on Test 1, it predicts Test 2's `T_probe` in modeled mode with RMS ≤ 0.5 °C over the whole night, and hold powers at 35/45/60 °C within 10 %.

### 3.5 `empirical_arx` (optional; implement last)

**What it represents.** A pure black-box difference equation at a fixed sample time, fitted in one linear least-squares solve. Useful for comparison and for a signals-and-systems write-up on z-domain models.

**Kind:** `DiscreteModel`, `native_dt = 1.0` s (configurable at fit time only).

```
y[k] = T_probe[k] − T_room
y[k] = −a1·y[k−1] − … − a_na·y[k−na] + b1·u[k−nk] + … + b_nb·u[k−nk−nb+1]
```

States: the last `na` values of y and the last `nk + nb − 1` values of u, named `y_1 … y_na`, `u_1 …`. `input_delay_s = 0` (the delay is `nk` inside the model). Params: `na`, `nb`, `nk` (integers, set at fit time, not GUI sliders), coefficient arrays `a`, `b`, `native_dt`.

`step(x, u, env, dt, params)` must raise if `dt ≠ native_dt`. The run loop handles this by stepping discrete models at their native rate.

**Fit:** build the regression matrix from resampled logs; solve with `numpy.linalg.lstsq`; select `(na, nb, nk)` over na, nb ∈ {1, 2, 3}, nk ∈ {0 … 30} by **simulation** RMS on validation runs (not one-step error). Reject any fit with a pole outside the unit circle.

**Tests:** fitting to data generated by `empirical_sopdt` (sampled at 1 s, no noise) recovers a model whose simulated response matches to 0.01 °C; all poles inside the unit circle.

---

## 4. Fitting (the `sysid` package)

One entry point used by `api.fit` for every model:

```python
fit(model_name, runs: list[MeasuredRun], *,
    free: list[str],                    # param names to fit; others fixed at the starting set
    start: ParamSet | None = None,
    per_run_free: list[str] = ["T_room"],  # fitted separately for each run (also: initial plate/x1 state)
    grid: dict[str, list[float]] | None = None,  # e.g. {"theta_s": [0, 5, ..., 60]}: brute-force outer loop
    validate_on: list[MeasuredRun] = [],
) -> FitResult
```

Requirements:
- **Simulation error**, not one-step-ahead error: replay each run's logged watts through the model from its initial state and minimize Σ (simulated − measured)² over all samples, using `scipy.optimize.least_squares` with bounds from the `Param` metadata and `x_scale` set to the parameter magnitudes.
- Preprocessing via `load_log` + resample to 1 s (temperature linear, duty zero-order hold); duty → watts with `P_rated_W`.
- Delay parameters are fitted by `grid`, never by the gradient optimizer (the cost isn't smooth in θ).
- **Fit only identifiable combinations.** Before trusting a fit, check the parameter correlation matrix from the Jacobian. Any pair with |correlation| above 0.95 isn't separately identifiable from that data. `FitResult` must then report the combination the data do constrain, with its uncertainty, and leave the individual values marked "not identified". Known cases: `C_plate_J_per_K` and `R_plate_water_K_per_W` → report `tau_plate_s = C_plate · R_plate_water` (session 5: about 195 s); `T_room` and `tau2_s` on a short cool-down (model-B-rough-constants §4). To fit such a pair, fix one member at a plausible value (§2.1a) and fit the other, or fit the combination directly through a reparameterized `Params`.
- Never fit what can be measured cheaply: water mass (scale), heater watts (plug-in meter), `k_evap` (weighing). Pass them as fixed.
- A run starting at rest gets `"rest"` init with `T_room` either given or fitted. A run starting hot gets `"explicit"` init with the first measured temperature and the remaining states fitted.
- `FitResult` contains: fitted `ParamSet` (with `source` filled in), per-run fitted values, train and validation RMS / max error / peak error per run, residual arrays, the Jacobian-based standard errors (labeled "optimistic"), and `.save_toml(path)`.
- Works for the physics models too (grey-box calibration). For `theoretical_4node` the recommended `free` list is `["C_plate_J_per_K", "R_plate_water_K_per_W", "R_plate_tote_K_per_W", "R_water_tote_K_per_W", "tau_probe_s"]`, with volume measured, not fitted.

**Acceptance:** `fit("empirical_sopdt", [session_5], free=["K_K_per_W","tau1_s","tau2_s"], grid={"theta_s":[0,5,10,15,20,30]})` reproduces K = 1.28 ± 0.02, τ₁ = 167 ± 10 s, τ₂ = 6370 ± 150 s, θ = 10 s.

---

## 5. Things not to do

- Don't put quantization, sensor noise or the 0.75 s conversion timing in any model; that's the sensor block.
- Don't put duty, PWM or `P_rated` inside a model; that's the actuator.
- Don't let a model read the controller, the setpoint or wall-clock time.
- Don't implement delay inside `derivatives`; use `input_delay_s`.
- Don't silently change shipped default parameters. A new fit is a new parameter-set file.
- Don't treat `session_15.csv`, `session_2.csv` or `pid_logs1.csv` as training data; their setups are unknown (model-B-rough-constants §5). They may appear in exploratory notebooks only.

## 6. Order of work

1. `theoretical_1node` + its exact-solution test (validates the solver interface).
2. `empirical_fopdt`, `empirical_sopdt` + the delay FIFO in the run loop + golden test on session 5.
3. `theoretical_4node` / `theoretical_3node` + tests 1 to 5.
4. `fit()` + acceptance test; calibrated parameter set for `theoretical_4node` against session 5 and 4.
5. `empirical_sopdt_measured_tote` (structure, tests 1 to 4 now; the `targets` option in `fit()`; real fitting once Tests 1 and 2 are logged).
6. `empirical_sopdt_tote` (structure and tests now; fitting on runs of 6 h or more).
7. `empirical_arx`.
8. A short `docs/models/` page per model, generated from this file's "What it represents" text plus the parameter table, so the GUI can show it as help.
