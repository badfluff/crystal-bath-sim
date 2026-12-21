# The tote's air temperature and the data-driven model

*21 Dec 2026. Answers: does the data-driven model account for the tote air? How much error does that cause? What data-driven fixes exist? The numbers come from simulation (`research/analysis/tote.py`, `research/analysis/tote2.py`, `research/analysis/totefig.py`), because the old logs have no tote-air reading.*

## Short answers

1. **No. Today's data model (`empirical_sopdt`) doesn't account for the tote air.** It assumes the beaker loses heat to a fixed "room" temperature. A warming tote looks to it like a room that slowly gets warmer, which it can't represent. Only the placeholder variant `empirical_sopdt_tote` has a slot for it, and that slot is unfitted.
2. **The error is invisible in a 1-hour fit and large over hours.** In simulation, a model fitted to one session-5-style hour matches that hour to within 0.02 °C. Run for 10 hours, it ends up **0.5 to 4.8 °C off**, and it gets the power needed to hold 50 °C wrong by up to **about 20 %**. The size depends on how slowly the tote warms, which we don't know yet.
3. **The best fix is to measure the tote air and feed it to the model as a second input.** In the same simulation, that cuts the 10-hour error from 4.5 °C to **0.2 °C**, using only 1 hour of training data. Without the sensor, a hidden "tote state" can be fitted, but only from long runs (6 hours or more).

## 1. Why the current model can't see it

`empirical_sopdt` says: steady-state temperature = room + K × heater watts. Inside a closed tote, the bath actually loses heat to the **tote air**, and the tote air itself sits above room by an amount that grows with the heat leaking into it:

```
T_tote ≈ T_room + α · (T_water − T_room)        (after the tote settles, α roughly 0.2 to 0.5)
```

That's positive feedback with a long delay. The hotter the bath, the warmer its surroundings, so the less heat it loses. Two consequences:

- **The real steady-state gain is K / (1 − α), not K.** A short fit measures something close to K, because the tote hasn't warmed up yet.
- **There's a third time constant** (the tote warming up: minutes to hours) that a 1-hour log barely contains.

The old logs show hints. Session 4 fits best with an "effective room" of 23.6 °C, which is probably the tote air rather than the room. The 2026-07-14 log refits with an effective room of 27.5 °C and a shorter τ₂. Both look like a warm tote.

## 2. How much error (simulation)

**Setup.** I used Model A (`theoretical_4node`) as a stand-in "true bath", because we know exactly what its tote is doing. I fed it session 5's actual heater sequence, then fitted `empirical_sopdt` to the result, exactly as I did with the real data. Then I ran both on a 10-hour test: 20 minutes at full power, then the constant power that holds the true bath at 50 °C. I repeated this for three plausible totes.

| Tote | Tote time constant | 1-h fit error | Error after 2 h | after 4 h | after 10 h | Hold-power error at 50 °C |
|---|---|---|---|---|---|---|
| Light (air + thin walls, C ≈ 3000 J/K) | ≈ 15 min | 0.006 °C | −0.2 °C | −0.4 °C | −0.5 °C | +2 % |
| Heavy (hot plate base + walls, C ≈ 12000 J/K) | ≈ 1 h | 0.016 °C | −1.2 °C | −3.2 °C | −4.5 °C | +18 % |
| Well insulated (light, half the wall loss) | ≈ 15 min | 0.024 °C | −1.5 °C | −3.4 °C | −4.8 °C | +19 % |

![Tote effect](figures/tote_effect_sim.png)

**The point of the table:** every row fits the training hour almost perfectly. Our real fit of session 5 (0.025 °C RMS) would look the same in any of these cases. **A good short fit tells us nothing about the tote.**

### What that error means in practice

- **For controller tuning:** not much. The fast part of the model (plate lag τ₁ ≈ 160 s, delay θ ≈ 10 s) comes out right in every case, and those set loop stability and overshoot. A PI controller tuned on today's model will still be stable.
- **For feedforward:** significant. A 20 % error in hold power is about 4 W. Recall that a 0.5 °C/h ramp changes the needed power by only about 0.7 W. So the tote error is about 6× bigger than the ramp signal itself, and the integrator has to carry it. An integrator can do that, since the tote drifts over hours, but it's the integrator's main job during a ramp.
- **For multi-day open-loop simulation:** large. Any "what does a 3-day ramp look like" run with today's model will be several degrees off in absolute temperature, and its power trace will be wrong by the same 10 to 20 %.
- **During a slow cooling ramp specifically,** the tote cools as the bath cools, lagging behind it. That lag acts like a slowly changing disturbance, smoothest at slow ramp rates. Closed-loop it's benign; open-loop prediction needs the tote.

## 3. Data-driven ways to deal with it

From most to least recommended:

### A. Measure the tote air and use it as a model input (recommended)

Put a second DS18B20 in the tote air (same one-wire bus), and log it. The model then has two inputs, heater watts and measured tote-air temperature:

```
x1' = (K · P(t − θ) − x1) / τ1
x2' = (x1 + β·(T_tote(t) − T_room) − x2) / τ2      # β ≈ 1: the water "sees" the tote air
T_probe = T_room + x2
```

The tote is no longer a hidden state; it's a measured disturbance, like the room temperature.

- In simulation: **fitted on the same 1 hour, 10-hour error 0.2 °C** (versus 4.5 °C without it).
- Fitting stays simple, because it's still a linear model with one extra input.
- To *simulate* a future run (where there's no measured tote trace yet), add a small second model for the tote itself: `T_tote' = (γ·(T_water − T_room) − (T_tote − T_room)) / τ_tote`, fitted from the same log. Because both temperatures are measured, both models are identifiable from short data. Put together, this is a data-driven two-node model, and it is the natural successor to `empirical_sopdt`.
- Bonus: the controller can use the tote reading directly for feedforward on hardware: `P_ff = (T_set − T_tote)/K' + C·dT_set/dt`.

### B. Fit a hidden tote state, without a sensor (`empirical_sopdt_tote`)

Possible, but only with long data. In simulation:

| Training data | 10-hour test error |
|---|---|
| 1 h (session-5 style) | 2.4 °C max: the fit can't find the tote |
| 7.5 h (the same hour, plus 3 h at 25 W and 3 h at 10 W) | 0.006 °C: essentially exact |

Rule of thumb: the run must last at least about 3 tote time constants after a power change, and include at least two different power levels. The overnight staircase in the test plan is designed to satisfy this, so we get B as a cross-check even though A is the main route.

### C. Estimate it on the fly (controller side, complements A or B)

Treat the tote/room effect as a slowly drifting offset `d(t)` and estimate it online from the gap between measured and predicted temperature: a Kalman filter or disturbance observer with a random-walk disturbance. It's cheap enough for the ESP32. It also absorbs HVAC swings, lid changes and evaporation, which no offline fit can. In effect it's a smarter integrator, and a good Stage 6 topic. It doesn't make the *simulator* more accurate, though, so it's not a substitute for A.

### D. Also log room temperature (third sensor outside the tote)

This separates "the tote warmed up" from "the room warmed up" (HVAC, day/night). It costs one more DS18B20 and helps both A and B. Worth doing for the structured tests.

## 4. Proposed changes to the model catalog

| Model | Change |
|---|---|
| `empirical_sopdt` | Unchanged. Document it as "short-horizon model; valid for about 1 h, or with a feedback controller" |
| new `empirical_sopdt_measured_tote` | Option A: inputs `[u_heater_W, T_tote_measured]`; plus its companion tote model for forward simulation. Becomes the default data-driven model once tote-air data exists |
| `empirical_sopdt_tote` | Keep (option B). Fit only on runs of 6 h or more with two or more power levels |

I'll add these to `model-implementation-guide.md` once you agree with the direction.
