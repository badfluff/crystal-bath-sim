# Model B: Data-driven bath model

*Draft 1, 21 Dec 2026. Spec for implementation later; nothing is coded or fitted yet. Companion file: [model-A-theoretical.md](model-A-theoretical.md).*

**Goal of this model:** let the logs decide. Model A starts from physics and guesses the numbers. Model B starts from the measured response and asks for the *simplest* model that reproduces it, with no claim about what each piece physically is. If the best Model B needs, say, two time constants and a 40 s delay, that tells us how many of Model A's states actually matter.

---

## 1. Grey box or black box?

| Approach | What it is | Pros | Cons |
|---|---|---|---|
| Grey box | Model A's equations, with its parameters fitted to data | Parameters stay physical | It's really "Model A, calibrated", not a separate model. Can't reveal that A's structure is wrong |
| **Black box, low order (recommended)** | Linear transfer function from heater watts to probe temperature, plus dead time. Order chosen by validation | Few parameters, quick to fit, standard for control tuning (SIMC/lambda rules use exactly this form). Independent of Model A, so comparing them means something | No internal temperatures (plate, tote) to look at; linear only |
| Black box, discrete (ARX) | `y[k] = Σ a_i y[k−i] + Σ b_j u[k−j−n_k]` fitted by linear least squares | Fits in one line of NumPy; very direct link to signals-and-systems z-transforms | Tied to one sample time; noise-sensitive; poles harder to interpret |

**Recommendation:** Model B is the **black-box low-order continuous model**, with ARX as an optional second candidate (`DiscreteModel`) if it turns out to fit better. Calibrating Model A against data ("Model A-fit") is still useful, and it falls out of the same fitting code for free, but it is a different thing from Model B.

## 2. Model structure

Input `P(t)` in watts (from the actuator: `duty × P_rated`). Output `T_probe`. Work in deviation from the room: `y = T_probe − T_room`.

Candidate structures, from simplest to richest. We fit all of them and pick by validation error (section 5), not by training fit.

| Name | Transfer function `Y(s)/P(s)` | Params | Physical hunch |
|---|---|---|---|
| **B1 FOPDT** | `K e^{−θs} / (τ s + 1)` | K, τ, θ | Water only; plate + probe squashed into θ |
| **B2 SOPDT** | `K e^{−θs} / ((τ₁ s + 1)(τ₂ s + 1))` | K, τ₁, τ₂, θ | Plate (minutes) feeding water (hours). **Expected winner** |
| **B3 SOPDT + slow pole/zero** | `K (τ_z s + 1) e^{−θs} / ((τ₁ s + 1)(τ₂ s + 1)(τ₃ s + 1))` | K, τ₁, τ₂, τ₃, τ_z, θ | Adds the tote warming up over tens of minutes |
| B-ARX (optional) | discrete, orders `(n_a, n_b, n_k)` chosen by validation | a's, b's | none (pure black box) |

- `K` (K/W) is the steady-state gain: degrees above room per watt. `1/K` is the total heat loss coefficient in W/K. Any "transfer factor" (heat that never reaches the water) is absorbed into `K`, so the actuator uses `η = 1` for this model.
- `θ` is a pure time delay. In the simulator it's a FIFO buffer on the input, so the solver never sees it.
- Room temperature isn't logged. Treat `T_room` as **one fitted constant per session** (bounded to 17 to 25 °C), unless Tommy has a room reading for that day.

### Optional nonlinearity (only if B2 fails a validation test)

Heat loss isn't quite linear in ΔT (natural convection goes up like ΔT^1.25, radiation like T⁴). If B2 fits well at 50 °C but badly at 30 or 70 °C, add a static loss curve, which makes it a Hammerstein-style model:

```
loss(y) = y/K · (1 + β·y)          # β fitted; β = 0 gives back the linear model
```

## 3. How it plugs into the simulator

Each candidate is implemented as a `ContinuousModel` (roadmap draft 2, §4.2), by writing the transfer function as a chain of first-order lags. B2 becomes:

```
dx₁/dt = (K · P(t − θ) − x₁) / τ₁
dx₂/dt = (x₁ − x₂) / τ₂
T_probe = T_room(t) + x₂
```

| Interface item | Model B |
|---|---|
| `name` | `"empirical-fopdt"`, `"empirical-sopdt"`, `"empirical-sopdt3"`, (`"empirical-arx"` as a `DiscreteModel`) |
| `Params` | K, τ's, θ, (β), each with unit, bounds and the **fit uncertainty** (± from the fit), plus the dataset they came from |
| `state_names` | `("x1", "x2")` etc. (internal, not physical) plus the delay buffer |
| `derivatives(t, x, u_heater_W, env, params)` | The chain above. Needs the delayed input: the model declares `input_delay_s = θ` and the run loop provides the delayed watts |
| `outputs(x, params)` | `T_probe` only (no plate or water temperature; this model doesn't know them) |
| `linearize()` | Trivial (it is linear). The delay is reported separately, or as a Padé approximation for python-control |

**One small addition to the roadmap interface:** an optional `input_delay_s` attribute on models (default 0). The run loop keeps a FIFO of past heater watts and passes the delayed value. Model A could use it too, if its fit ever needs pure dead time. I'll pass this to the roadmap thread.

Saved fits live in `configs/models/empirical_<name>_<date>.toml` so the GUI can list them as choosable models.

## 4. Data we have (quick inventory, not analysed)

Logged at about 1 Hz; temperature in 1/16 °C steps; the power column is the **commanded duty** (0 to 1), not the relay state. No room temperature, water volume or lid state is logged.

| File | Length | What happens | Use for |
|---|---|---|---|
| `session_5.csv` | 56 min | Room → full power for about 12 min → PID settles at 50 °C (about 5 °C overshoot) | **Train**: best open-loop step in the set |
| `session_4.csv` | 40 min | Holding 50 °C, then heater off, free cool-down 50.6 → 42.9 °C | **Train**: cleanest look at the losses |
| `session_15.csv` | 3.4 h | **Manual 5% for 2.6 h** (23.6 → 32.8 °C, still climbing), then off, cools to 21.4 °C | **Train**: low-power, near-room behaviour. But see question 2 |
| `session_2.csv` | 38 min | PID warm-up to 50 °C, overshoot to 55 °C | Validate |
| `Log 2026-07-14 00-52-41.csv` | 2.1 h | PID warm-up, overshoot to 57.6 °C, long hold at 50 °C | **Validate**: long closed-loop run |
| `pid_logs1.csv` | 2.0 h | Setpoint steps 50 → 60 → 55 → 50 | **Validate**: multiple setpoints (tests linearity) |
| `tempLogs25.csv`, `temperature_logs1-3.csv` | various | No power column | Not usable for fitting (no input); maybe for sanity checks |

A first glance, just enough to set the fit's starting values and bounds:

- Full-power slope around 2 °C/min (session 5) → `K/τ ≈ 2/60/180` per watt, so roughly `K ≈ 1.3 K/W` if `τ ≈ 2 h`.
- Hold at 50 °C with 12 to 20 % duty (22 to 36 W). If room was about 20 °C, that's `K ≈ 0.8 to 1.4 K/W`, consistent.
- Session 4 free cooling fits `τ ≈ 1.7 to 2.1 h`, depending on the assumed room temperature.
- Session 5: after power-on, the probe barely moves for the first 30 to 60 s, then ramps. So `θ + τ₁` is around a minute.
- **Session 15's cool-down is about 15 to 20 min, roughly 6× faster than session 4's.** Something was different in that run (lid off? less water? probe out of the water?). Until we know, I'd leave session 15 out of the first fit.

## 5. Fitting procedure

1. **Load and normalize** every log with the shared `load_log` (roadmap §5): seconds since start, one column name for power, convert duty → watts with `P_rated = 180`.
2. **Resample** to a uniform 1 s grid (temperature: linear interpolation; duty: zero-order hold, since that's what the actuator does).
3. **Trim** each file to the parts with a known input (drop rows with a bad sensor flag).
4. **Fit by simulation error, not one-step-ahead error.** For a candidate structure and parameters, replay the logged watts through the model from the logged starting temperature, and compare the *simulated* probe temperature to the *measured* one over the whole run. Minimize the sum of squared errors with `scipy.optimize.least_squares` (bounded, with `x_scale`), fitting shared dynamics (K, τ's, θ) across all training sessions plus one `T_room` and one initial internal state per session. One-step-ahead fits look great and simulate badly, especially with 1/16 °C quantization; simulation error is what a controller designer cares about.
5. **Delay θ**: the fit is poorly behaved in θ, so grid-search θ over 0 to 120 s in 5 s steps and fit the rest at each value.
6. **Uncertainty**: from the Jacobian at the solution, plus a check that fitting each training session alone gives similar numbers. Large spread = the model is missing something.
7. **Choose the order**: fit B1, B2 and B3, then score each on the **validation** files (closed-loop runs replayed open-loop with their logged duty). Pick the simplest one within about 10% of the best validation RMSE.

## 6. Acceptance criteria

The chosen Model B is "good enough" when, on the validation files:

- RMS error under 0.5 °C over the whole run, and under 0.25 °C during holds.
- Peak overshoot after a warm-up predicted within 1 °C (this is the effect that broke the PID).
- Residuals look like noise plus quantization, with no slow trend (a trend means a missing slow pole, such as the tote).
- `pid_logs1.csv` (50 / 55 / 60 °C) fits with one set of parameters. If it needs different K at each setpoint, add the β nonlinearity.

## 7. How Model A and Model B get compared

Same harness for both: replay each validation log's duty through each model, overlay against the measurement, report RMSE and peak error. Also compare their **step responses** and **poles** directly (Model A's `linearize()` vs Model B's τ's). Where they disagree tells us which physical guess in Model A is off: a K mismatch points at `R_wb`/`R_br` (losses), a τ₁ mismatch at `C_p`/`R_pw` (plate), and a missing slow pole at the tote.

## 8. Better data for the next fit (optional, when convenient)

The existing logs are enough to start. A dedicated run would pin things down much better, and should log the **relay state**, the water volume, the lid state, and ideally a second DS18B20 in the tote air:

1. From room temperature, 100% for 15 min, then off for at least 1 hour (clean step up and down).
2. Hold 30%, then 15%, each until it levels off (2 to 4 hours each; ideal overnight). Each plateau measures the loss at one temperature directly.
3. A few 30 s full-power pulses from a steady hold (shows the delay very clearly).

## 9. Implementation checklist

1. `load_log` + resampling (shared with the rest of the backend).
2. `EmpiricalLTI(ContinuousModel)` with order 1 to 3 and `input_delay_s`.
3. `fit_empirical(logs, structure, train/validate split) -> FitResult` (params, uncertainties, per-session room temperatures, residuals).
4. Save/load fits to TOML; register them as selectable models.
5. Plots: measured vs simulated per session, residuals, parameter spread across sessions.
6. Optional: `EmpiricalARX(DiscreteModel)`.
7. Write-up/notebook: what system identification is, why simulation error beats one-step error, and what the fitted poles mean physically.

## 10. Questions for Tommy

1. For each session (at least 4, 5, 15 and the 2026-07-14 log): water volume, beaker lid on or off, tote lid on or off, stirrer on?
2. What was different in session 15? Its cool-down is about 6× faster than session 4's.
3. Which PWM period was the firmware using for each log (2 s now; was it 20 s earlier)?
4. Is the `heating_power` column the commanded duty or the measured relay on-fraction? (I'm assuming commanded duty.)
