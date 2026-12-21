# Model B: rough constants from the existing logs

*21 Dec 2026. First-pass numbers from old, unstructured logs, meant to get the simulator started. They will be replaced once the structured tests with the new tote-air sensor are done. Scripts that reproduce every number are in [`/analysis/`](../../research/analysis/).*

## Result

The **two-pole model with a short delay (B2)** fits session 5 to within one sensor step for the whole hour. With no change to its dynamics, it also predicts session 4's cool-down to the same accuracy. The one-pole model (B1) is clearly worse.

| Constant | Value | Meaning |
|---|---|---|
| `K` | **1.28 K/W** | Steady state: every watt of heater power holds the bath 1.28 °C above room. Equivalently, the bath loses 1 / 1.28 ≈ **0.78 W per °C** above room |
| `τ₁` | **167 s (2.8 min)** | Fast pole: how long the hot plate takes to "charge up" before heat flows into the water at full rate |
| `τ₂` | **6370 s (1.77 h)** | Slow pole: water heat capacity × loss resistance. Sets how fast the bath drifts back to room |
| `θ` | **10 s** | Pure delay: probe lag plus sensor conversion time |
| `T_room` | 20.62 °C (session 5) | Not a model constant; it is an input for each run |

Input to the model is heater watts = logged duty × 180 W. Fit quality on session 5: RMS error **0.025 °C**, max error 0.11 °C, peak overshoot predicted as 54.85 °C vs. 54.88 °C measured.

![Session 5 fit](figures/b_fit_session5.png)

---

## 1. Which data, and why

| File | Used? | Reason |
|---|---|---|
| `session_5.csv` | **Fit** | Starts at rest at room temperature (20.62 °C, flat for the first 70 s with the heater off), so the starting state is known. Then a clean full-power step (72 s to about 14 min), a taper, about 18 min with the heater essentially off (under 2 W), and a slow return to a 50 °C hold. One run shows heating, overshoot, coasting and cooling. |
| `session_4.csv` | **Check** | Heater switched off 15 s into the log at 50.6 °C, then 40 min of free cooling. Good for testing the loss side. |
| `session_15.csv` | Not used | Tommy thinks the probe may have come out of the water. |
| `Log 2026-07-14…`, `session_2.csv`, `pid_logs1.csv` | Tried as validation, not trusted (section 5) | Setup unknown (water volume, lids, firmware). |
| `tempLogs25`, `temperature_logs1-3` | Not usable | No heater power column, so there is no input to fit against. |

Preprocessing, identical for every file: convert timestamps to seconds from the first row; resample to a uniform 1 s grid (temperature interpolated linearly, duty held from the last sample, which is what the PWM actually does); multiply duty by 180 W.

## 2. Reading the constants straight off the data (by hand)

Before any fitting, the plots already give each constant roughly. This is how the fit's starting values were chosen, and it's a check that the fit isn't fooling us.

**Steady heating rate.** In session 5, between 7 and 14 minutes the temperature rises in a straight line at **1.94 °C/min** (least-squares line over 400 to 800 s). At full power, almost all 180 W goes into warming things up, so:

```
effective heat capacity ≈ P / (dT/dt) ≈ 180 W / (1.94/60 K/s) ≈ 5570 J/K
```

That is slightly high because about 7 W is already being lost at 30 °C. Correcting for that gives about 5300 J/K, and the full fit (section 3) gives 4980 J/K. Model A's guess was 4400 J/K for the water and glass plus about 500 J/K for the plate, which is 4900 J/K. **So the heater appears to deliver all or nearly all of its 180 W** (within about 10 %). That only holds if the volume really was 1 L.

**The plate's lag (τ₁).** The heating rate doesn't jump to 1.94 °C/min when the heater turns on. It builds up over about 3 minutes (figure below). A first-order lag reaches 63 % of its final value after one time constant. Here the rate reaches 63 % of 1.94 (that is, 1.22 °C/min) 172 s after switch-on. So **τ₁ ≈ 170 s** (this includes the 10 s delay, so it slightly overestimates). Extending the straight part of the ramp back to 20.62 °C hits the time axis at 239 s, about 167 s after switch-on: same answer, by the tangent method from controls class.

![Heating rate build-up](figures/b_rate_buildup.png)

**Losses and the slow pole (τ₂).** From 28 to 40 min in session 5, the heater is essentially off (about 1 W) and the bath cools at **0.265 °C/min at 53.3 °C**. Newton cooling says `dT/dt = −(T − T_room)/τ₂`, so

```
τ₂ ≈ (53.3 − 20.6) / (0.265/60) ≈ 7400 s
```

That is close to the fitted 6370 s. The fitted value is lower because the fit also accounts for the leftover heat still draining out of the plate.

**Gain (K).** Combine the two: heat capacity ≈ τ₂ / K, so `K ≈ τ₂ / C ≈ 6370 / 5000 to 7400 / 5300 ≈ 1.27 to 1.40 K/W`. Cross-check with a hold: the 2026-07-14 log holds 50 °C at 12 to 13 % duty (about 22.5 W) with the room at about 21.3 °C. That gives `K ≈ (50 − 21.3) / 22.5 ≈ 1.28 K/W`. Same number, from a different day.

**Delay (θ).** The probe shows nothing for the first few seconds after switch-on, but at this resolution that's hard to read by eye. The fit settles it (next section).

## 3. The fit

**Model (B2, from [model-B-data-driven.md](model-B-data-driven.md)):**

```
x₁' = (K · P(t − θ) − x₁) / τ₁        # plate stage
x₂' = (x₁ − x₂) / τ₂                  # water stage
T_probe = T_room + x₂
```

**Method:** replay the logged watts through the model, starting at rest (x₁ = x₂ = 0, T_room = 20.62 °C, the measured resting temperature), and adjust K, τ₁, τ₂ to minimize the squared difference between simulated and measured temperature over the entire run (`scipy.optimize.least_squares`). This is "simulation error": the model never sees the measured temperature after t = 0, so it can't cheat by correcting itself. θ was searched on a grid:

| θ (s) | 0 | 5 | **10** | 15 | 20 | 30 |
|---|---|---|---|---|---|---|
| RMS error (°C) | 0.050 | 0.035 | **0.025** | 0.028 | 0.040 | 0.072 |

K, τ₁ and τ₂ barely move across that grid (K 1.26 to 1.31, τ₁ 142 to 180 s, τ₂ 6260 to 6580 s), so the constants are robust to the delay choice.

**One-pole model (B1) for comparison:** best fit K = 1.55 K/W, τ = 8200 s, θ = 120 s, with an RMS error of 0.58 °C and a max error of 1.0 °C. It has to fake the plate with a long dead time, so it reacts too sharply once the delay passes, and it underestimates the overshoot (54.50 vs 54.88 °C). The errors are systematic (see the orange residual in the first figure), not noise. **B1 is rejected.** That matters for tuning, because the textbook FOPDT tuning rules would be working from the wrong model.

The formal ± uncertainties from the fit are tiny (K ± 0.0003) and overly optimistic, because the residuals are mostly quantization steps, not independent noise. A more honest spread comes from section 5: K is probably good to about ± 25 % across setups.

## 4. Check: session 4, never used in fitting

Keep K, τ₁, τ₂, θ from session 5. Fit only what is unknown for this run: the room temperature and how "charged" the plate was at the start. Result: **RMS error 0.028 °C**, max 0.10 °C, over 40 minutes of cooling. The fitted room temperature is 23.6 °C. That is higher than session 5's, which fits Model A's prediction that the tote air warms up during a hold.

![Session 4 check](figures/b_check_session4.png)

**Caution:** session 4 alone can't separate room temperature from τ₂. Fixing T_room anywhere from 18 to 26 °C and refitting τ₂ gives 7900 to 5700 s, all with errors under 0.05 °C. A slow cooling curve over 8 °C simply doesn't contain enough information to tell "colder room, slower cooling" from "warmer room, faster cooling". **This is the single best argument for the tote-air sensor:** it turns T_room from a guess into a measurement.

## 5. The other logs (why they aren't trusted yet)

Replaying the session 5 model on the other logs with power data:

| Log | Error with session 5 constants | Refit freely | Likely reason |
|---|---|---|---|
| `Log 2026-07-14` | RMS 0.93 °C, peak 1.4 °C low | K 0.96, τ₁ 164 s, τ₂ 4600 s, T_room 27.5: RMS 0.07 °C | τ₁ is the same. K, τ₂ and T_room trade off again. The bath was also already warming at the start (21.3 → 21.5 °C in the first minute with the heater off), so it wasn't at rest |
| `session_2` | RMS 2.9 °C | Never fits well (RMS ≥ 0.47 °C) | Something changed mid-run, or the probe moved |
| `pid_logs1` (June 2025) | Predicts 8 °C too hot | Effective K about half | Different (older) setup or firmware: maybe more water, no tote, or a different meaning of the power column |

**What's consistent everywhere:** τ₁ ≈ 160 to 180 s, the plate lag. **What varies:** K and τ₂, which depend on water volume, lids and the tote, the things that changed between these old runs.

## 6. How the constants go into the simulator

As a `ContinuousModel` named `empirical_sopdt`, with the default parameter set saved as `configs/models/empirical_sopdt_session5.toml`:

```toml
[model]
name = "empirical_sopdt"
source = "session_5.csv, fit 2026-12-21, see plan/models/model-B-rough-constants.md"

[params]
K_K_per_W   = 1.28     # steady-state gain, degrees above room per heater watt
tau1_s      = 167      # plate stage
tau2_s      = 6370     # water stage
theta_s     = 10       # input delay
P_rated_W   = 180      # actuator: duty -> watts (eta = 1, absorbed into K)
```

### What these numbers say about control (useful already)

- **Holding 50 °C** in a 20.6 °C room takes (50 − 20.6) / 1.28 ≈ **23 W, about 13 % duty.**
- **Natural cooling at 50 °C** is (50 − 20.6) / 6370 × 3600 ≈ **16.6 °C/hour**, about 33× faster than a 0.5 °C/hour ramp. During a slow cooling ramp the heater does almost all of the work. To ramp at 0.5 °C/h from 50 °C you need about 23 W − (5000 J/K × 0.5/3600 K/s) ≈ **22.3 W.** So the ramp changes the power by only 0.7 W compared with holding still. That makes **feedforward from this model** (`P_ff(T) = (T − T_room)/K`) the obvious backbone of the cooling controller, with the PI only cleaning up a watt or two of error.
- **Overshoot** comes from τ₁: about 3 minutes of heat is "in flight" in the plate when the heater turns off. A full-power warm-up has to cut back roughly 3 to 5 minutes before the target, which matches what the PID logs show.

### How B2 relates to Model A

| Model B constant | Corresponds to in Model A | Model A's first-principles guess | Fitted |
|---|---|---|---|
| τ₁ | about C_p · R_pw (plate) | about 200 s | 167 s |
| τ₂ | about (C_w + C_p) × total loss resistance | about 2.4 h (open room); less with a warm tote | 1.77 h |
| 1/K | total loss conductance | about 0.5 W/K (beaker only) | 0.78 W/K |
| θ | probe lag τ_s + conversion | about 10 s | 10 s |
| τ₂ / K | C_w + C_p (if η = 1) | 4900 J/K | 4980 J/K |

The only real disagreement is the loss conductance: the bath loses about 50 % more heat than Model A's estimate for the beaker walls. The extra path is probably the hot plate itself (its housing and the exposed rim losing heat to the tote). Model A should raise its plate loss term (lower `R_pb`) when it's calibrated.

## 7. What the structured tests should measure to firm this up

1. Weigh the water (fixes the heat capacity, so K and τ₂ separate cleanly).
2. Log the tote-air and room temperatures (removes the T_room / τ₂ trade-off).
3. Log the relay state as well as the commanded duty.
4. Run a session-5-style test from a fully settled start: about 1 h off, 15 min at full power, then off for 1 h or more.
5. Hold 2 or 3 fixed duties (for example 10, 15, 20 %) to a plateau, to check that K is the same at 35, 45 and 55 °C (linearity).
