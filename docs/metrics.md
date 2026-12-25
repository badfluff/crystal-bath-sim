# Metrics: scoring a run

`bathsim run` prints a table of scores for every run and saves it as `<name>_metrics.csv`. From Python:

```python
r = api.simulate(scn)
print(r.metrics())                                        # the whole table
r.metrics().get(1, "rate_error_rms_C_per_h")              # one value: phase 1, counting from 0
print(api.compare({"gentle": r, "firmware": other}))      # side by side
```

## Phases

A run is scored in phases, because overshoot means nothing on a ramp and a cooling rate means nothing in a hold. Each recipe segment is a phase. For other targets, each straight stretch is one, except that a curve given as `points` counts as one ramp for as long as it keeps falling (or rising).

- **step:** the target jumps, then stays. The first phase counts as a step unless it is a ramp.
- **hold:** the target stays where it was.
- **ramp:** the target moves.

## True or measured?

| Column | Uses | Good for |
|---|---|---|
| true | The model's exact probe temperature | Comparing controllers in simulation |
| measured | The sensor's readings | Comparing a simulation with a real log |

The measured scores are usually a little worse, because the DS18B20 reads in 0.0625 °C steps.

## What each score means

**Ramps**

- **Rate error:** fit a straight line to the temperature in a sliding window, and compare its slope with the target's. RMS is the typical error and worst is the largest.
  - **10 min window:** is the cooling *smooth*? This is the main score.
  - **60 min window:** is the *overall rate* right? Don't use it alone. A bath swinging up and down every half hour still looks fine here, because the swings cancel.
  - **Worst after the first hour:** leaves out the start, when the bath is still learning to follow the slope.
- **Reversals:** how often the bath went the wrong way by more than 0.05 °C (warming during a cooling ramp). **Largest move the wrong way** is the biggest such move, even if it is too small to count.

**Steps**

- **Overshoot:** how far the bath went past the target.
- **Settling time:** hours until it stays within ±0.25 °C for the rest of the phase. "not settled" means it never did, so the step is too short or the controller keeps swinging.

**Holds and ramps**

- **Ripple:** what is left of the error after removing its best straight line. A constant offset or a slow drift is not ripple.
- **Mean error:** positive means too warm. On a cooling ramp, a small positive value is normal lag.

**Steps and holds**

- **Steady error:** the mean error over the last quarter of the phase.

**Every phase**

- **RMS error**, **mean duty**, and the share of time at 0% and 100% duty. If the heater is at 0% for most of a cooling ramp, first check whether the controller is switching fully on and off. If it isn't, the recipe asks the bath to cool faster than it can by itself.

## How small a difference is real?

In simulation, the true scores are exact. On hardware, the sensor sets a floor. This is what a *perfect* 0.5 °C/h ramp scores when seen through the simulated DS18B20:

| Window | Rate error, RMS | Rate error, worst |
|---|---|---|
| 10 min | 0.04 °C/h | 0.08 °C/h |
| 60 min | 0.003 °C/h | 0.008 °C/h |

So two real runs whose 10 min scores differ by less than about 0.1 °C/h can't be told apart.

Readings are averaged over 1 minute before reversals are counted. Otherwise a reading that flickers between two sensor steps would count as the bath warming up.

**Slower ramps are harder for the controller too.** At 0.25 °C/h the bath takes 15 minutes to cross one sensor step, so the controller sees a staircase and nudges the heater at each stair. In a test on `empirical_sopdt` (55 to 51 °C at 0.25 °C/h, then to 45 °C at 0.5 °C/h, firmware PID with Ki 0.00002), the slower ramp had a 10 min rate error of 0.057 °C/h and the faster one 0.017. With the sensor's rounding switched off, both were about 0.016.

## Changing the windows and thresholds

```python
r.metrics(api.MetricOptions(rate_window_min=20, reversal_C=0.1))
```

A window needs at least 5 recorded samples, so keep `sim.record_dt_s` at 60 or less for the 10 min score. Scores that can't be computed show as "-".

## Scoring a hardware log

`api.score_phase(phase, t, T, target, smooth=True)` works on plain arrays, such as those from `api.load_log`. Describe the stretch to score with `api.Phase("ramp", t_start_s, t_end_s, T_start_C, T_end_C)`.
