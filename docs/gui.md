# The window

```bash
uv sync --extra gui
uv run --extra gui bathsim gui configs/scenarios/grow_3day.toml
```

Without a file, it opens the last one you used. On Linux and WSL, Qt may also need `sudo apt install libegl1 libxkbcommon0`.

![The window](figures/gui_window.png)

## Plots

| Plot | Shows |
|---|---|
| Temperature | The bath (its true temperature at the probe) and the target, dashed |
| Error | Bath minus target |
| Cooling rate | Slope of the bath over 10 min, as in the main [score](metrics.md), and the target's slope, dashed |
| Heater duty | Averaged over 10 min, or over 1% of a run shorter than 17 h |

- **Scroll** to zoom in time and **drag** to move. **Double-click** or press Home to see the whole run. All plots move together.
- **Point** at a time to read every plot there.
- **The height fits itself** to what is in view. It leaves out the heat-up, until the bath is first within 0.25 °C of its target, because that would flatten everything after it. Zoom into the heat-up to see it.

## Panels

Every panel can be dragged to another place, onto another panel to make tabs, or out of the window. The ❐ button, or a double-click on the title, detaches a panel and puts it back. **View** lists all panels, and has **Reset layout**. The window remembers your layout.

On WSL, a detached panel may refuse to be dragged back into the window. Use its ❐ button.

**View > Theme** chooses light, dark, or whatever the system uses.

## How it is built

The code is in `src/bathsim/gui/` and uses only `bathsim.api`.

| Module | Does |
|---|---|
| `workbench.py` | Holds the open file and its [`Session`](session.md), and tells the panels about changes |
| `window.py` | Panels, menus, layout |
| `plots.py`, `traces.py` | The plots, and the numbers they draw |
| `theme.py` | Colors |

Panels only talk to the workbench, never to each other. Runs, scores and curves are worked out on the session's background thread, so the window doesn't freeze.
