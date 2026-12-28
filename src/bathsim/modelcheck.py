"""The same scenario on several models, to see whether a controller only works on one.

No model is the real bath. A controller that scores well on all of them has a better chance there.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace

from bathsim.core.closedloop import SimResult, SimulationCancelled
from bathsim.core.registry import MODELS
from bathsim.core.scenario import InitialSpec, ModelSpec, Scenario, simulate


def on_model(scenario: Scenario, name: str) -> Scenario:
    """The scenario on another model, with that model's own default values.

    A start with explicit states only fits the model it was made for, so the other models start
    at rest at the same room temperature.
    """
    if name == scenario.model.name:
        return scenario
    changes: dict[str, object] = {"model": ModelSpec(name)}
    if scenario.initial.mode == "explicit":
        changes["initial"] = InitialSpec("rest", T_room=scenario.initial.T_room)
    return replace(scenario, **changes)


def check_models(
    scenario: Scenario,
    models: Iterable[str] | None = None,
    *,
    on_done: Callable[[str, SimResult | Exception], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    workers: int = 2,
) -> dict[str, SimResult | Exception]:
    """Run the scenario on several models (default: all of them).

    A model that can't run gives its exception instead of a result, and the others go on.

    Args:
        scenario: What to run. Its own model keeps the values it has.
        models: Names of the models.
        on_done: Called with a name and what came out, as soon as each is ready. It is called
            on the thread that called this function.
        cancel: Asked now and then whether to stop, from other threads.
        workers: How many runs go at the same time.

    Raises:
        SimulationCancelled: If ``cancel`` returned True.
    """
    names = list(MODELS.names() if models is None else models)
    results: dict[str, SimResult | Exception] = {}
    with ThreadPoolExecutor(workers) as pool:
        runs = {pool.submit(simulate, on_model(scenario, n), cancel=cancel): n for n in names}
        try:
            for run in as_completed(runs):
                failure = run.exception()
                if isinstance(failure, SimulationCancelled):
                    raise failure
                if failure is not None and not isinstance(failure, Exception):
                    raise failure
                results[runs[run]] = outcome = failure or run.result()
                if on_done is not None:
                    on_done(runs[run], outcome)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    return {name: results[name] for name in names}
