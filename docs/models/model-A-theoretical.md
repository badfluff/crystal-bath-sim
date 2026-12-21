# Model A: Theoretical (first-principles) bath model

*Draft 1, 21 Dec 2026. Spec for implementation later; nothing is coded yet. Companion file: [model-B-data-driven.md](model-B-data-driven.md).*

**Goal of this model:** predict the bath temperature from physics alone, using masses, specific heats, geometry and textbook heat-transfer coefficients. No parameter comes from fitting the logs. That makes it the model we *understand*, and it gives us a yardstick: when Model B (fit to data) disagrees with Model A, the disagreement tells us which physical assumption is wrong.

---

## 1. Physical setup being modeled

From Tommy's answers:

- 180 W SH-2 hot plate with magnetic stirrer, switched by an SSR (on/off only).
- 1 L glass beaker of water (later: saturated salt solution), **with a lid**, sitting on the plate.
- Plate + beaker inside a **closed plastic tote with a lid** (insulation, buffers HVAC swings).
- DS18B20 in a **stainless waterproof probe**, tip about halfway down the water.
- Operating range 30 to 80 °C. Room about 20 °C.

The tote changes the picture from draft 1 of the roadmap in an important way. The beaker no longer loses heat to the room. It loses heat to the **air inside the tote**, and that air warms up. Rough numbers (section 4) say that at a 50 °C hold the tote air could sit **5 to 10 °C above room**, and it takes tens of minutes to get there. So the tote air is its own slow state, not a constant.

## 2. State diagram (thermal RC network)

Think of it as an electrical circuit: temperature = voltage, heat flow (W) = current, heat capacity C (J/K) = capacitor, thermal resistance R (K/W) = resistor, heater = current source, room = a fixed voltage source.

```
 P_in(t) ──►[ Plate  T_p, C_p ]──R_pw──►[ Water  T_w, C_w ]──R_wb──►[ Tote air T_b, C_b ]──R_br──► Room T_r(t)
                    │                          │      ▲                    ▲
                    └──────────R_pb────────────┼──────┼────────────────────┘
                                               │      └── P_stir (stirrer heat, small)
                                               ▼
                                     probe lag τ_s ──► T_s ──► quantize 1/16 °C ──► controller
```

### States

| State | Meaning | What it lumps together |
|---|---|---|
| `T_p` | Hot plate top | Aluminum/ceramic top plate + heating element + upper housing |
| `T_w` | Water | Water + glass beaker + stir bar (they move together when stirred) |
| `T_s` | Sensor reading before quantization | Steel probe + DS18B20 die |
| `T_b` | Tote interior | Air in the tote + inner tote walls + hot plate base/housing |

Room temperature `T_r(t)` is an **input** (a profile), not a state.

### Equations

All temperatures in °C, C in J/K, R in K/W, power in W.

```
C_p · dT_p/dt = P_in(t)            − (T_p − T_w)/R_pw − (T_p − T_b)/R_pb
C_w · dT_w/dt = (T_p − T_w)/R_pw   − (T_w − T_b)/R_wb − Q_rad(T_w, T_b) − Q_evap(T_w) + P_stir
τ_s · dT_s/dt = T_w − T_s
C_b · dT_b/dt = (T_w − T_b)/R_wb + Q_rad(T_w, T_b) + (T_p − T_b)/R_pb + Q_evap_cond − (T_b − T_r(t))/R_br
```

- `Q_rad = ε σ A_w [(T_w+273.15)⁴ − (T_b+273.15)⁴]`. Small at these temperatures but cheap to include. It can also be folded into `R_wb` as a linearized coefficient (option below).
- `Q_evap(T_w)`: latent heat carried off by evaporation. With the beaker lid on, most vapor condenses on the lid and drips back, so this is small. Model as `k_evap · p_sat(T_w)` (Antoine/Magnus formula for vapor pressure) with `k_evap` defaulting to a small value. `Q_evap_cond` is the part that condenses inside the tote and heats the tote air; set it equal to `Q_evap` (energy is conserved inside the tote).
- `P_stir`: stirrer motor heat that reaches the water, about 1 to 3 W. It is small, but near room temperature it matters, because it is heat the controller can't turn off.
- **Heat input** `P_in(t)` comes from the actuator block (section 6). For the theoretical model, `P_in = s(t) · P_rated · (V/V_rated)²`, where `s(t) ∈ {0,1}` or a duty average. All electrical power becomes heat in the plate. Losses from the plate are handled physically by `R_pb`, so there is no fudge "transfer factor" in this model (Model B gets one).

### Model options (flags on the model, all default as shown)

| Flag | Default | Effect when off / changed |
|---|---|---|
| `include_tote` | `True` | `T_b` is removed and replaced by `T_r(t)`. This is the "beaker in open room" model from roadmap draft 1. |
| `radiation` | `"linearized"` | `"full"` uses the T⁴ law; `"off"` drops it. Linearized = add `h_rad ≈ 4εσT̄³` into `R_wb`. |
| `evaporation` | `"lidded"` | `"open"` raises `k_evap` to the open-beaker value; `"off"` removes it. |
| `sensor_lag` | `True` | `T_s = T_w` directly. |
| `liquid` | `"water"` | `"solution"` swaps in density and specific heat of the salt solution (user-supplied). |

With every nonlinear option off, the model is **linear time-invariant**, with input vector `[P_in, T_r, P_stir]` and output `T_s`. That gives us an exact `A, B, C, D` state-space form (section 5), which is the bridge to Bode plots, poles and model-based tuning.

## 3. Assumptions (and how each could fail)

| # | Assumption | Why it's reasonable | Sign it's wrong |
|---|---|---|---|
| A1 | Water is perfectly mixed (one temperature) | Magnetic stirrer at fixed speed | Sensor reading depends on probe depth; noisy jumps. Fix: split water into two layers. |
| A2 | Plate is one lump | Aluminum conducts well | Fitted plate needs two time constants (fast element, slow body). Fix: add a 5th state. |
| A3 | Glass beaker bottom is part of `R_pw`, beaker mass is part of `C_w` | Glass is thin relative to the water | Response looks like an extra pole. |
| A4 | Tote air + walls + plate base is one lump | They are all coupled by air in a closed box | Very slow drift (hours) remains unexplained. Fix: split tote walls out. |
| A5 | Properties don't vary with temperature | Water `c_p` changes under 1% over 20 to 80 °C | Not likely to matter. Natural-convection `h` grows with ΔT^0.25; that's the main nonlinearity we ignore in the linear version. |
| A6 | Lid stops most evaporation | Lid on beaker + lid on tote | Water level drops over days. Then turn `evaporation="open"` and track mass loss. |
| A7 | Heater power is constant when on | Resistive element | Line voltage sag (`P ∝ V²`), element resistance drifts with temperature. A few % effect. |
| A8 | Heat of crystallization ignored | Crystal growth is slow (grams per day) | Not likely to matter for temperature. |

## 4. Parameter estimates from first principles

These are the **defaults** for Model A. Ranges show how uncertain each one is; the "confirm by" column says how to pin it down without curve fitting.

Geometry assumed: 1 L Griffin beaker, about 105 mm outer diameter, about 115 mm water height at 1 L. **Tommy: please measure the water volume you actually use, beaker diameter, and tote inside dimensions.**

| Param | Default | Range | Derivation | Confirm by |
|---|---|---|---|---|
| `P_rated` | 180 W | 170 to 190 | Nameplate | Kill-A-Watt reading with heater on |
| `V/V_rated` | 1.0 | 0.95 to 1.02 | US outlets 114 to 122 V | Same meter |
| `C_w` | 4400 J/K | 4000 to 4500 | 1.0 kg water × 4186 + about 0.25 kg glass × 830 | Weigh water and beaker |
| `C_p` | 500 J/K | 200 to 1000 | Guess: about 0.4 kg aluminum (900 J/kg·K) + ceramic + element | Weigh plate top if removable; otherwise Model B fit |
| `R_pw` | 0.4 K/W | 0.15 to 0.8 | Glass bottom (4 mm, k = 1.1 W/m·K, A ≈ 0.0087 m²) ≈ 0.42, + stirred-water film (h ≈ 800) ≈ 0.14, + contact gap, minus the part of the plate wider than the beaker | Plate surface temp (IR thermometer) at a steady hold |
| `R_wb` | 2.0 K/W | 1.2 to 3.5 | Beaker side (A ≈ 0.038 m²) + lid (0.0087 m²), natural convection h ≈ 5 to 8 plus linearized radiation h ≈ 5: about 0.45 to 0.5 W/K total | Cool-down with heater off |
| `R_pb` | 3.0 K/W | 1.5 to 8 | Exposed plate rim + housing, h ≈ 10, A ≈ 0.03 m² | Hard to isolate; leave for Model B |
| `C_b` | 3000 J/K | 1000 to 8000 | Tote air (about 50 L, 60 J/K) is tiny; inner tote walls (about 2 kg PP, 1900 J/kg·K) and the hot plate base dominate | Log a second sensor in the tote air |
| `R_br` | 0.4 K/W | 0.2 to 1.0 | Tote surface about 1 m², h_in ≈ h_out ≈ 5 W/m²K in series, ≈ 2.5 W/K | Same second sensor |
| `τ_s` | 10 s | 3 to 30 | Stainless probe in stirred water (vendor figures around 5 to 15 s) | Move probe from cold to hot stirred water; time the 63% point |
| `P_stir` | 2 W | 0 to 5 | Small stirrer motor | Run stirrer only, heater off, see equilibrium above room |
| `k_evap` | lidded: small | | Lid returns condensate | Weigh beaker before/after a long run |
| Sensor quantization | 0.0625 °C | | DS18B20 12-bit | Fixed (logs confirm 1/16 °C steps) |
| Sensor conversion time | 0.75 s | | Datasheet, 12-bit | Fixed |

### What these numbers predict (sanity checks)

- **Full-power heating rate** at mid-range: about `180 W / 4400 J/K ≈ 2.4 °C/min` minus losses.
- **Loss at a 50 °C hold**: water to tote ≈ (50 − T_b)/2.0, and the tote settles where its loss to the room matches. Solving the steady state gives T_b ≈ 25 to 30 °C and about 10 to 12 W from the water, plus plate losses. So the hold duty would be around 10 to 15 % of 180 W.
- **Free cool-down time constant** (heater off, tote equilibrated): about `C_w · R_wb ≈ 2.4 h`, stretched further because the warm tote cools slowly too.
- **Lag**: plate time constant `C_p · R_pw ≈ 200 s` plus `τ_s ≈ 10 s`. That's the "30 s+" delay Tommy sees, and it also predicts the overshoot after cutting power, because the plate stores `C_p · (T_p − T_w)` joules that still flow into the water.

A first glance at the logs (no fitting) is in the same ballpark: full-power slope about 2 °C/min (session 5), hold duty 12 to 20 % at 50 °C, and a free-cooling time constant of about 2 h (session 4). So the structure looks right; Model B will tell us how far off each number is.

## 5. Linear state-space form

With linearized radiation, no evaporation, state `x = [T_p, T_w, T_s, T_b]ᵀ`, input `u = [P_in, T_r, P_stir]ᵀ`, output `y = T_s`. Writing `g_ij = 1/R_ij`:

```
A = [ −(g_pw+g_pb)/C_p     g_pw/C_p                 0         g_pb/C_p
       g_pw/C_w           −(g_pw+g_wb)/C_w          0         g_wb/C_w
       0                   1/τ_s                   −1/τ_s     0
       g_pb/C_b            g_wb/C_b                 0        −(g_wb+g_pb+g_br)/C_b ]

B = [ 1/C_p   0          0
      0       0          1/C_w
      0       0          0
      0       g_br/C_b   0     ]

C = [ 0  0  1  0 ]          D = 0
```

The model class should expose this as `linearize(x_op)` so analysis code (python-control: poles, Bode, step response) and the exact zero-order-hold integrator (`A_d = e^{A·Δt}`) can use it. The four eigenvalues of `A` are the four time constants of the system: with the default numbers they come out at about 10 s (probe), 160 s (plate), 15 min (tote air) and 2.3 h (water against all losses).

## 6. Heat input: on/off edges or averaged power? (Tommy's point 4)

Roadmap draft 2, section 6, answers this for the whole simulator: **averaged power by default, exact on/off edges as a switchable actuator, plus a comparison study.** This section adds the numbers from Model A that back that up. The model itself doesn't care which one you pick. It only ever sees heater watts.

The plate is a low-pass filter with a time constant of a few minutes (`C_p · R_pw ≈ 200 s`), and the water adds a much slower one. For a PWM with period `T_pwm` and duty `d`, the water's temperature ripple is roughly

```
ΔT_w,ripple ≈ [P · T_pwm · d(1−d) / C_w] × [T_pwm / (2π · C_p·R_pw)]
              (ripple if heat went straight in)   (attenuation by the plate)
```

| PWM period | Ripple on water (d = 0.5) | vs. one sensor step (0.0625 °C) | Extra effective delay (≈ T_pwm/2) |
|---|---|---|---|
| 2 s (firmware now) | ≈ 0.00003 °C | about 2000× smaller | 1 s |
| 20 s (old setup) | ≈ 0.003 °C | about 20× smaller | 10 s |
| 60 s | ≈ 0.03 °C | about half a step | 30 s |

So for this plant, **averaging loses essentially nothing in amplitude even at 20 s**. What it does lose is the *timing*: a new duty command takes effect, on average, half a period late. The averaged actuator should therefore carry an optional `delay = T_pwm/2`. With that, "averaged" and "edges" should agree to well below sensor resolution at 2 s, and the comparison test in roadmap §6 will show where they stop agreeing.

The "transfer factor" in Tommy's formula (`power in = element power × duty × transfer factor`) does not appear in Model A. All electrical power becomes heat in the plate, and the heat that misses the water is modeled physically by `R_pb` (plate to tote air). In Model B the same thing shows up as a fitted gain.

## 7. Interface this model implements

Model A is a `ContinuousModel` as defined in roadmap draft 2, §4.2:

| Interface item | Model A |
|---|---|
| `name` | `"theoretical"` |
| `Params` | dataclass with every parameter in section 4 (unit, default, bounds, one-line source) plus the option flags in section 2 |
| `state_names` | `("T_plate", "T_water", "T_probe", "T_tote")`, or without `T_tote` when `include_tote=False` |
| `initial_state(params, init)` | Default: everything at room temperature. Or from a given starting water temperature with the plate and tote at their steady-state values |
| `derivatives(t, x, u_heater_W, env, params)` | The four equations in section 2. `env` supplies `T_room(t)` and stirrer on/off (`P_stir`) |
| `outputs(x, params)` | `T_probe` (required), `T_water`, `T_plate`, `T_tote`, `P_loss_W` (total heat leaving the water), `P_to_water_W` |
| `linearize(x_op, params)` | Yes: `A, B, C, D` from section 5 (exact when nonlinear options are off) |
| `numba_derivatives()` | Yes, later (Stage 5). The equations are plain float arithmetic |
| Extra helper | `hold_power(T, T_room, params)`: steady-state watts needed to hold `T`. Used for feedforward and for comparing against the logged hold duties |

The probe lag is a model state (roadmap D-4.1 (a)); the sensor block only adds quantization, noise and the 0.75 s sample timing. The input is heater watts (D-4.2); the actuator turns duty into watts with `η = 1` for this model.

## 8. Implementation checklist

1. `PlantParams` for Model A with every parameter above: unit, default, range, one-line source.
2. `TheoreticalBath(PlantModel)` with the option flags in section 2.
3. `linearize()` returning `A, B, C, D`.
4. `hold_power(T, T_room, params)` from the steady state of the equations.
5. Tests:
   - Losses off, heater on: energy in = Σ C·ΔT within tolerance.
   - Heater off: every state decays to `T_r`, none goes below it.
   - Linear version: RK4 matches `expm(A·t)` to tight tolerance.
   - `include_tote=False` reduces to the draft-1 three-state model.
   - Averaged actuator vs exact `SlowPWM` edges at 2 s: max difference in `T_water` below 0.01 °C.
6. Notebook / write-up: derive section 2 from an energy balance, show the RC analogy, plot the four poles, and compare the open-loop step response to session 5.

## 9. Questions for Tommy

1. What volume of water do you usually use, and what are the beaker and tote inside dimensions?
2. During the logged sessions, were the beaker lid and tote lid both on every time? (Session 15's cool-down looks about 6× faster than session 4's, which suggests something was different.)
3. Would you add a second DS18B20 (it's on the same one-wire bus) in the tote air? It would turn `T_b` from a guess into a measurement, and it's the cheapest way to test assumption A4.
