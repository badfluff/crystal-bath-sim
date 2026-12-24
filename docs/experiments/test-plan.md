# Structured test plan for the bath

*Draft 1, 21 Dec 2026. Goal: get every constant both models need, plus one independent validation run, from as few runs as possible. In total: about 20 minutes of bench checks, one afternoon run, one overnight run, and one optional long validation run.*

## At a glance

| Test | Length | Heater mode | What it pins down |
|---|---|---|---|
| **0. Bench checks** | about 20 min, no heating | none | Water mass, real heater watts, probe lag, sensor offsets |
| **1. Step and coast** | about 4 h, one afternoon | manual duty | Plate lag τ₁, delay θ, total heat capacity, heater efficiency, losses and the tote's warm-up and cool-down |
| **2. Overnight holds** | about 13 h, overnight | firmware PID, 3 setpoints | Hold power at 3 temperatures (linearity), tote steady-state rise, hidden-tote fit (≥ 6 h) |
| **3. Ramp rehearsal** (optional, validation only) | 10 to 24 h | PID with a slow ramp or staircase | Never used for fitting. Checks that the models predict a realistic crystal run |

Tests 1 and 2 are for fitting. Test 3 is the exam. Doing them in this order matters: each starts from the state the previous one leaves, or from a full cool-down.

---

## Equipment and logging

**You already have:** the water probe, Wi-Fi logging at about 1 Hz, manual duty mode (session 15 used it) and the PID with setpoints.

**Easy additions (do these before Test 1):**

| Addition | Cost and effort | Why |
|---|---|---|
| **2nd DS18B20: tote air.** Hang it mid-height in the tote, about 10 cm from the beaker, not touching anything, shielded from the plate's direct radiation (a loose foil tent or paper tube) | One probe on the same one-wire bus; a firmware change to read two addresses | The single most valuable addition (see `docs/models/tote-air-effect.md`) |
| **3rd DS18B20: room**, outside the tote, away from vents and the tote itself | Same bus | Separates "tote warmed up" from "the room changed" |
| **Log the relay state** (on/off) alongside the commanded duty | Firmware: one more column | Lets us check the PWM and averaging assumptions directly |
| **Kitchen scale** | You probably have one | Water mass (heat capacity) and evaporation (weigh before and after each run) |
| **Plug-in power meter** (Kill-A-Watt type, about $25) | Recommended | Real heater watts and line voltage. Measuring this is much cheaper than fitting it, and it removes one uncertain number from every model |

**Log columns** (one row per control loop, about 1 Hz), using the names the simulator's log loader (`bathsim.data.load_log`) already reads:

| Column | Meaning |
|---|---|
| `timestamp` | ISO time (required) |
| `temperature` | Water probe, °C (required) |
| `target` | Setpoint, °C (0 or blank when there's no target) |
| `heating_power` | Commanded duty, 0 to 1 |
| `T_tote` | Tote-air probe, °C (new) |
| `T_room` | Room probe, °C (new) |
| `relay_on` | Relay state at that instant, 0 or 1 (new) |
| `control_mode`, `sensor_valid` | As the current logger writes them |

Write **every sensor on every row**, repeating each probe's last good reading if it wasn't re-read that loop. Blank cells load as NaN and would break the fits. The loader keeps `T_tote`, `T_room` and `relay_on` as extra columns.

**Run sheet** (one per run, a text file next to the CSV): date; water mass (g) before and after; beaker lid on/off; tote lid on/off; stirrer dial setting; probe depth; firmware version or PWM period; and a timestamped list of anything you did ("14:32 opened tote to check").

**Rules that keep the data clean:**
- Don't open the tote during a run. If you must, write the time on the run sheet.
- Same stirrer setting for every run.
- Start Tests 1 and 2 from a **fully cold** system: heater off for 4 h or more (overnight is best), so water, plate and tote are all at room temperature.

---

## Test 0: Bench checks (about 20 min, no heating)

1. **Weigh the water.** Weigh the empty beaker (with stir bar), then with water. Use about 1000 g. Write both numbers down. The beaker mass goes into the glass heat capacity.
2. **Sensor agreement.** Put all three probes together in the beaker of room-temperature water, stirring, for 10 minutes. Log it. Any constant difference between them is a calibration offset that we subtract later. DS18B20s can differ by a few tenths of a degree, and that matters when we compare tote air to water.
3. **Probe time constant.** Hold the water probe in room air until it reads steady, then plunge it into a stirred cup of hot tap water (about 45 to 50 °C). Log at full rate. The time to reach 63 % of the jump is `τ_probe`. Do it twice.
4. **Heater watts.** Plug the hot plate into the power meter. With the beaker on the plate, set manual 100 % for 30 s and read the watts and volts (stirrer on, so you know its share too: also read the watts with the heater at 0 %). Then turn the heater off. If you don't have a meter yet, skip this and heater power stays a sampled range in the models.

**Gives:** `C_water` (no longer fitted), `τ_probe` (separates θ into "probe" and "everything else"), sensor offsets, and `P_rated` (or tells us `η` must be fitted).

## Test 1: Step and coast (about 4 h)

Start cold. Tote lid and beaker lid on, stirrer on.

| Phase | Do | Length | What it reveals |
|---|---|---|---|
| 1a. Baseline | Manual 0 %, just log | 30 min | Room level and drift, stirrer heating (does water creep above room?), sensor noise |
| 1b. Full-power step | Manual 100 % until the water reads 55 °C | about 20 min | τ₁ (plate lag) and θ from the start of the rise; total heat capacity and heater efficiency from the straight part of the ramp |
| 1c. Coast | Manual 0 % | 90 min | Loss conductance from the cooling rate; how much heat was stored in the plate (overshoot after cut-off); the tote warming up then cooling down |
| 1d. Pulses | At about 45 °C: three pulses of 100 % for 60 s, 15 min apart | 45 min | Very clean τ₁ and θ: each pulse is a near-impulse response at a known operating point |
| 1e. Final coast | Manual 0 % | 30 min (or more) | More loss data at a lower temperature |

Total about 3.5 to 4 hours. Phases 1b and 1c reproduce session 5 under controlled conditions, with the tote sensor added. Phase 1d is cheap and gives the sharpest look at the fast dynamics.

## Test 2: Overnight holds (about 13 h)

Start cold, or run straight after Test 1 if it's late and the system is below 45 °C. Same lids and stirrer setting.

Use the existing PID (closed loop is fine for fitting, as long as the duty is logged):

| Phase | Setpoint | Length | What it reveals |
|---|---|---|---|
| 2a | 60 °C | 4.5 h | Hold power at 60 °C once the tote has settled (use the average duty over the last hour) |
| 2b | 45 °C | 4 h | Same at 45 °C. The transition (heater off, cooling from 60 to 45 °C, about 1 h) is another free coast |
| 2c | 35 °C | 4 h | Same at 35 °C, where the tote barely warms and the room matters most |
| 2d | off | until you wake up | One more coast from 35 °C toward room |

**Weigh the covered beaker** (with water, lid and stir bar) right before 2a and right after 2c. The mass lost over about 12.5 hours at known temperatures gives the evaporation coefficient `k_evap` directly. The expected loss with the lid on is roughly 2 to 40 g, so a 1 g kitchen scale works, and a 0.1 g scale is better at the low end.

**Why holds instead of fixed duties:** with a fixed duty, the water takes 6 to 8 hours to settle, because its time constant is about 2 h. With the PID holding the water, only the tote needs to settle (15 to 60 min). So three operating points fit in one night instead of three nights.

**Gives:**
- Hold power at 35, 45 and 60 °C → is the loss linear in temperature (one K), or does it curve (evaporation, convection)?
- Tote air vs. water at each steady state → the tote's α (how much it warms per degree of water).
- A run over 6 h with several power levels → enough to fit the hidden-tote model (`empirical_sopdt_tote`) as a cross-check of the measured-tote approach.
- Plenty of PID behavior to check the Python port of your controller against.

**If the 4-hour holds are too long for your schedule,** 3 hours each still works. Check in the log that the duty has stopped drifting by the end of each hold.

## Test 3: Ramp rehearsal (optional, validation only)

This is the dress rehearsal for crystal growing, and it is never used for fitting:

1. Hold 50 °C for 1 h.
2. Cool at 0.5 °C/h down to 40 °C (20 h), or for as long as you can let it run.

The firmware has no ramp yet. Either add a few lines that lower the setpoint by `rate × dt` each loop (best; you'll need this anyway), or step the setpoint down by 0.5 °C every hour by hand or on a timer.

**Gives:** a hard, realistic test. If the models, fitted on Tests 1 and 2, predict this run's temperature and duty trace well, we can trust the simulator for designing the ramp controller. It also gives the first real measurement of ripple and reversals during a slow ramp.

---

## What each constant comes from

| Constant | Main source | Cross-check |
|---|---|---|
| Water heat capacity `C_water` | Test 0 (scale) | Test 1b ramp slope |
| Heater power `P_rated`, efficiency `η` | Test 0 (meter) | Test 1b ramp slope |
| Probe lag `τ_probe` | Test 0 dunk | θ from Test 1d |
| Plate lag `τ₁` (`C_plate`, `R_plate_water`) | Test 1d pulses | Test 1b onset, 1c overshoot |
| Delay `θ` | Test 1d pulses | Test 1b |
| Water losses `R_water_tote`, `K`, `τ₂` | Test 1c/1e coasts | Test 2 hold powers |
| Plate losses `R_plate_tote` | Test 2 hold powers vs. Test 1 coasts | none |
| Tote `C_tote`, `R_tote_room`, `α`, `τ_tote` | Tote sensor in Tests 1 and 2 | Hidden-tote fit on Test 2 |
| Linearity (one K or a curve) | Test 2 (three holds) | none |
| Stirrer heat `P_stir` | Test 1a baseline | none |
| Evaporation `k_evap` | Test 2 weighing (before 2a, after 2c) | Scale, before and after every run |

## Optional extras (only if curious)

- **Tote lid off:** repeat Test 1c with the tote lid open. This measures directly how much the tote helps.
- **Room swing:** leave Test 2's final coast running through a day/night cycle to see how much the room temperature affects the bath through the tote.
