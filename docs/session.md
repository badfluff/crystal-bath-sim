# Session: the object behind a front end

`Session` holds the current scenario and adds what a window needs: undo, runs in the background, pinned results and notifications. It computes nothing itself. A session's result is exactly what `simulate()` returns, so scripts and sweeps can keep calling `simulate()` directly.

```python
from bathsim import api

s = api.Session(api.load_scenario("configs/scenarios/heat_to_50.toml"))
s.run()
s.pin("before")
s.set_value("controller.params.Ki", 0.00002)
s.run()
print(api.compare({**s.pinned, "now": s.result}))
s.undo()
```

## Editing

| Call | What it does |
|---|---|
| `set_value(path, value)` | Change one value, with the same paths as `--set` |
| `set_values({path: value, ...})` | Change several as one undo step |
| `choose_model(name, param_set="")` | Switch model and drop the old one's parameters |
| `choose_controller(name, file=None, param_set="")` | The same for the controller, built in or from your own file |
| `choose(section, name, **values)` | The same for any block, such as `choose("sensor", "ideal")`. `choose("room", None)` removes the room section |
| `set_scenario(scn)` | Replace everything |
| `open(scn)` | Start over with another scenario. Forgets the history and the result, keeps the pins |
| `undo()`, `redo()`, `can_undo`, `can_redo` | Step through the history |
| `begin_edit()`, `end_edit()` | Everything in between is one undo step. Call them when a slider is pressed and released |
| `scenario`, `settings`, `issues` | The current scenario, every adjustable value, and every problem |
| `save(path)` | Write a TOML file |

- **A path that can't exist,** such as an unknown section, **is refused** with a `ValidationError`. A misspelled parameter name counts as a bad value.
- **A bad value is kept** and listed in `issues`, and runs are refused until it is fixed. A form can then show the field in red while you type.

## Running

| Call | What it does |
|---|---|
| `run()` | Run now and return the result |
| `run_async()` | Run in the background and return at once |
| `check()` | `issues` and the prepared run together. `run_async(s.check().run)` checks the scenario once instead of twice |
| `cancel()` | Stop. No result will follow |
| `wait(timeout=None)` | Wait for the background run |
| `running`, `result`, `error` | Is something running, the newest result, and why the latest run failed |
| `is_current` | Whether `result` matches the current scenario and controller file |
| `pin(name)`, `unpin(name)`, `pinned` | Keep results to compare with |

**If you call `run_async()` during a run,** the newest scenario waits its turn, replacing any that was already waiting. A run younger than 0.25 s may still finish (`Session(scn, grace_s=...)` changes that). An older one is dropped. Fast runs therefore keep updating the plot while you drag a slider, and slow outdated ones don't hold you up.

## Notifications

`on_change(listener)` calls `listener(event)` on every change, and returns a function that stops it. `event.kind` is one of:

| Kind | `event.value` |
|---|---|
| `scenario` | None. The scenario or its controller file changed |
| `run_started` | None |
| `progress` | Finished fraction, 0 to 1 |
| `result` | The `SimResult` |
| `run_failed` | A message |
| `cancelled` | None. Only after `cancel()`. A run dropped for a newer one is followed by the next `run_started` instead |
| `pins` | None |

**Events of a background run arrive on the background thread,** and a window may only be touched from its own thread. In Qt, pass them through a signal, which moves them over:

```python
class Bridge(QObject):
    event = Signal(object)

bridge = Bridge()
session.on_change(bridge.event.emit)

def show(event):                       # runs on the window's thread
    if event.kind == "scenario" and not session.issues:
        session.run_async()
    elif event.kind == "result":
        plot(event.value)

bridge.event.connect(show)
```

Call the session's own methods from the window's thread only. The exception is `cancel()`, which is safe from anywhere.

## Editing your controller file

Every run uses the file as it is when the run is requested, so saving the file and running again is enough. Call `reload_controller()` to refresh what the window shows, such as newly added parameters. `Session` doesn't watch files; that is up to the front end.

Each result keeps the text of the controller file that made it, in `result.meta["controller_source"]`. If you edit the file, `is_current` turns false, and a pinned result still shows its own version. CSV files used by `points` targets are not tracked this way.
