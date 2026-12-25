"""The whole closed loop predicts a real run that nothing was fitted to."""

import numpy as np
import pytest

from bathsim import api
from bathsim.controllers.firmware_pid import FirmwarePID


@pytest.mark.parametrize("decide_on", ["reading", "period"])
def test_predicts_session_2(log_dir, decide_on):
    """Heating to 50 °C with session 2's gains, on a model fitted to session 5.

    The board decided at every reading, so that is the like-for-like comparison. Deciding once
    per 2 s period should make no practical difference. Room temperature wasn't logged; 22 °C
    is the lowest reading in the log.
    """
    run = api.load_log(log_dir / "session_2.csv")
    on = np.flatnonzero(run.target_C > 0)  # the target is 0 before and after the run
    t0, t1 = run.t_s[on[0]], run.t_s[on[-1]]
    gains = api.find_param_set("firmware_pid", "session2_2026-07-15").params
    r = api.run_closed_loop(
        "empirical_sopdt",
        FirmwarePID(gains),
        50.0,
        api.InitialConditions.rest(22.0),
        float(t1 - t0),
        decide_on=decide_on,
    )
    late = (run.t_s >= t0 + 600) & (run.t_s <= t1)
    error = np.interp(run.t_s[late] - t0, r.t, r["T_probe"]) - run.T_C[late]
    assert np.sqrt((error**2).mean()) < 0.5
    assert abs(error[-1]) < 0.5
    assert run.T_C[on[-1]] > 54.5  # the overshoot being predicted is real
