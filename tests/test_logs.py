import numpy as np
import pytest

from bathsim.data.logs import load_log

ALL_LOGS = [
    "Log 2026-07-14 00-52-41.csv",
    "pid_logs1.csv",
    "session_15.csv",
    "session_2.csv",
    "session_4.csv",
    "session_5.csv",
    "tempLogs25.csv",
    "temperature_logs1.csv",
    "temperature_logs2.csv",
    "temperature_logs3.csv",
]


@pytest.mark.parametrize("name", ALL_LOGS)
def test_every_log_loads(log_dir, name):
    run = load_log(log_dir / name)
    assert run.t_s[0] == 0.0
    assert np.all(np.diff(run.t_s) > 0)
    assert len(run.T_C) == len(run.t_s)
    assert np.all(np.isfinite(run.T_C))
    if run.duty is not None:
        assert np.nanmin(run.duty) >= 0.0 and np.nanmax(run.duty) <= 1.0


def test_power_column_variants(log_dir):
    assert load_log(log_dir / "session_5.csv").duty is not None  # heating_power
    assert load_log(log_dir / "pid_logs1.csv").duty is not None  # heatingPower
    old = load_log(log_dir / "tempLogs25.csv")  # no power column
    assert old.duty is None
    with pytest.raises(ValueError, match="no heater power"):
        old.watts()


def test_timezones(log_dir):
    assert load_log(log_dir / "pid_logs1.csv").start.tzinfo is not None  # 'Z' suffix
    assert load_log(log_dir / "session_5.csv").start.tzinfo is None


def test_extras_numeric_only(log_dir):
    run = load_log(log_dir / "session_15.csv")
    assert {"pterm", "dterm", "iterm", "manual_power"} <= set(run.extras)
    assert "control_mode" not in run.extras  # text column skipped for now


def test_resample_rules(log_dir):
    run = load_log(log_dir / "session_5.csv")
    r = run.resample(1.0)
    assert r.t_s[0] == 0 and np.all(np.diff(r.t_s) == 1.0) and r.t_s[-1] < run.t_s[-1]
    # temperature interpolated, duty zero-order hold
    k = 500
    assert r.T_C[k] == pytest.approx(np.interp(500.0, run.t_s, run.T_C))
    i = np.searchsorted(run.t_s, 500.0, side="right") - 1
    assert r.duty[k] == run.duty[i]
    assert set(np.unique(r.duty)) <= set(np.unique(run.duty))


def test_heater_input_signal(log_dir):
    run = load_log(log_dir / "session_5.csv").resample(1.0)
    sig = run.heater_input(180.0)
    assert sig.value_at(10.5) == run.duty[10] * 180.0
