# PWM period and heater averaging

*Stage 2 study, December 2026. Reproduce it with `uv run --extra plot python scripts/pwm_period_study.py` (about two minutes).*

The real heater is a relay: 30% duty means 180 W for the first 30% of each period, then nothing. By default the simulator uses the `averaged` heater instead, a steady 54 W. This study asks two questions:

1. When does averaging give the wrong answer?
2. How long can the PWM period be before control gets worse?

## Short answers

- **Keep the 2 s period.** Control is about equally good up to 5 s in every model. A longer period gains nothing here.
- **Averaging is safe at 2 to 5 s.** The two heaters stay within 0.05 °C of each other with the default gains.
- **Above 5 s, check with `slow_pwm`.** From 20 s, two runs can differ by more than 0.5 °C at the same moment while heating.
- **The gains matter far more than the period.** Session 2's gains swing by about ±1 °C at every period tested.

## How it was tested

Every case ran on three models (`empirical_sopdt`, `empirical_fopdt`, `theoretical_4node`), with the simulated DS18B20 and a 20.6 °C room. "Default gains" are those in our firmware copy: Kp 0.05, Ki 0.0003, 3 °C integral band. Session 2 used Kp 0.04, Ki 0.001 and an 8 °C band.

- **Heating:** from room temperature to 50 °C, 3 hours.
- **Ramp:** hold 50 °C for 30 minutes, then cool at 0.5 °C/h. Errors are RMS from hour 3 to hour 6.

Unless a table names a model, it shows the **worst** of the three, because a good controller has to work on all of them.

## 1. Averaged against real switching

With the duty fixed at 50% there is no feedback, so the gap comes from averaging alone. Largest gap over 3 hours, in °C:

| Period | 2 s | 5 s | 10 s | 20 s | 30 s | 60 s | 120 s |
|---|---|---|---|---|---|---|---|
| `empirical_sopdt` | 0.008 | 0.021 | 0.041 | 0.083 | 0.126 | 0.258 | 0.539 |
| `empirical_fopdt` | 0.017 | 0.043 | 0.085 | 0.170 | 0.255 | 0.510 | 1.018 |
| `theoretical_4node` | 0.008 | 0.019 | 0.038 | 0.076 | 0.115 | 0.236 | 0.497 |

**The gap grows in proportion to the period, and it is a time shift.** The relay delivers its heat at the start of the period. Compared with a steady heater, the heat arrives earlier by

> lead = (1 − duty) × period / 2

At 50% duty and a 20 s period that is 5 s. While the bath warms at about 0.017 °C/s, 5 s is worth 0.08 °C, which matches the table. The first-order model is worst because it has nothing between the heater and the probe to smooth the switching.

**Feedback can stretch that small shift.** The same comparison with the default gains, heating to 50 °C:

| Period | 2 s | 5 s | 10 s | 20 s | 30 s | 60 s | 120 s |
|---|---|---|---|---|---|---|---|
| Largest gap at any moment | 0.035 | 0.045 | 0.113 | 0.583 | 1.947 | 5.492 | 5.650 |
| Difference in peak temperature | 0.009 | 0.009 | 0.034 | 0.075 | 0.087 | 0.496 | 0.747 |

The large gaps come from the integral band. The bath creeps up to 47 °C, where the integral switches on. Because it is creeping, a tiny temperature difference changes the *time* it crosses 47 °C by minutes. The two runs then do almost the same thing, one later than the other. That is why the peaks agree much better than the moment-by-moment temperatures.

**This corrects the Stage 2 plan.** The plan said averaging was safe up to 20 s, from a 1 °C step near 50 °C. A full heat-up is a harder test, and 5 s is the safer limit.

## 2. How long can the period be?

RMS error on the cooling ramp with real switching and the default gains:

| Period | 2 s | 5 s | 10 s | 20 s | 30 s | 60 s | 120 s |
|---|---|---|---|---|---|---|---|
| Worst model | 0.049 | 0.048 | 0.048 | 0.049 | 0.050 | 0.102 | 0.205 |

![Ramp error against PWM period, and the effect of the gains](figures/stage2_pwm_period.png)

The worst case is flat up to 30 s and doubles by 60 s. The left plot shows why that isn't the whole story: the two data-driven models already get worse at 10 to 20 s, from about 0.01 to 0.05 °C. The lines are uneven because errors this small are set by the sensor's 0.0625 °C steps.

**Very short on-times are rounded in reality.** If the relay only switches at mains zero crossings, as many do, each on-time is a whole number of half-cycles (8.3 ms at 60 Hz). At a 2 s period that is 0.4% duty, or 0.75 W. Rounding the duty this way changed the ramp error as follows:

| Model | Exact | Rounded |
|---|---|---|
| `empirical_sopdt` | 0.012 | 0.023 |
| `empirical_fopdt` | 0.004 | 0.012 |
| `theoretical_4node` | 0.049 | 0.050 |

It is visible but small, so it is no reason to leave 2 s. We haven't confirmed which kind of relay is on the bench.

## 3. The gains matter more

In simulation, session 2's gains never settle. On the ramp the error grows from almost nothing into a steady swing, on all three models and at every period. At 2 s the worst RMS error is **0.77 °C, against 0.05 °C** for the default gains (right plot).

The cause is the integral gain. With Ki lowered from 0.001 to 0.0003 and nothing else changed, the swing slowly dies away on all three models (tested at 2 s). The integral keeps adding heat faster than the slow bath can show the result, so it always overshoots. Stage 6 will explain this with phase margin.

Session 2 itself was stopped at the first overshoot, so the real bath has not confirmed the swing. The simulator did predict that overshoot: 55.1 °C against a measured 55.0 °C (`tests/test_session2_prediction.py`).

## What to use

| Job | Heater |
|---|---|
| Everyday runs, tuning and sweeps at a 2 to 5 s period | `averaged` |
| Any period above 5 s | `slow_pwm` |
| Final check of a controller before the real bath | `slow_pwm` |

`slow_pwm` is only a little slower to simulate: about 1.4 s for 3 hours of bath time at a 2 s period, against 1.0 to 1.2 s.
