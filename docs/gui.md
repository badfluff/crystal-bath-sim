# The window

```bash
uv sync --extra gui
uv run --extra gui bathsim gui configs/scenarios/grow_3day.toml
```

Without a file, it opens the last one you used. On Linux and WSL, Qt may also need `sudo apt install libegl1 libxkbcommon0`.

![The window](figures/gui_window.png)

## Settings

Everything a [scenario](scenarios.md) can set is on the left, in sections that fold. Point at a value to read what it does.

- **Drag a slider** and the plots follow. One drag is one undo step (Ctrl+Z). The scores wait until you pause. Until then the tables show the old ones in gray.
- **Click a value's name** to set its slider's lowest value, highest value and step. To start with, a slider goes up to ten times the present value, as long as that is allowed. The window remembers your ranges for each controller, model and so on.
- **Type any allowed value** in the box. The slider's range grows if needed. A value that isn't allowed turns red, and nothing runs until it is fixed.
- **A dot** marks what differs from the saved file.
- **Changing the shape of the target,** or another block, keeps what it can of the old one.
- **A recipe** is a table with one row per segment. Gray numbers are worked out, such as how long a ramp takes. The ⋯ menu inserts, moves and removes segments. The first one must be a step.
- **Pin run** (Ctrl+P) keeps the run on the plots and in the table, so you can compare it with the next ones. Each pinned run keeps its color. The table says which settings differ from the current run, and prints the best score in bold. **Restore** goes back to a pinned run's settings.
- **All scores** has every score. Click a segment above the plots to see only that one.
- **Model check** runs the same controller and target on every model, and marks the worst score of each column with ▲. No model is the real bath, so a controller that only does well on one of them is a risk. While this tab is in front, the plots show the models instead of the pinned runs. It starts again shortly after each change.
- **Real log** compares the model with a `.csv` log of the bath. The model gets the logged heater duty, and the table says how far its temperature is off. Change a value under Model, and the comparison follows, so you can fit a model by hand. Set the room temperature of that day under Room, because the logs don't have it.
- **Export** (File menu) writes the open plots as a picture, always on white, or every signal of the current run as `.csv`.
- **Your own controller:** *Make a copy to edit…* under Controller writes the current built-in controller to a `.cpp` file, uses it with the same values, and opens it in VS Code. Every time you save the file, it is compiled and run again. If it doesn't compile, the *Messages* tab lists the errors. Click one to go to its line. The old run and sliders stay until the file compiles.
- **Another editor:** set its command under Edit, Editor, such as `notepad++ -n{line} {file}`.

![The model check](figures/gui_model_check.png)

![A real log and the model](figures/gui_real_log.png)

![A compiler error in the window](figures/gui_messages.png)

- **Run on every change** can be switched off for slow runs. F5 then runs.

Saving writes the file anew, which removes its comments. The window asks first.

## Plots

| Plot | Shows |
|---|---|
| Temperature | The bath (its true temperature at the probe) and the target, dashed |
| Error | Bath minus target |
| Cooling rate | Slope of the bath over 3 min, as in the main [score](metrics.md), and the target's slope, dashed. A real log and its replay use 10 min, because the sensor's rounding disturbs shorter windows, and start 5 min in |
| Heater duty | **Controller output:** the duty the controller asked for at each decision, held until the next. **Heater on/off:** when the relay is on (100) and off (0). Choose one in the plot's title. |

**About Heater on/off:** a relay turns 30% duty into 30% of each period on, then off. With a 2 s period, a run of hours looks like a solid block, so zoom in to a few minutes to see the pulses. The default `averaged` heater gives the bath the same energy evenly over each period, and the plot then shows how a relay would switch for that duty. Choose `slow_pwm` under Heater to simulate the switching itself. A real log has only the duty.

- **Drag** over a plot to zoom in. A sideways drag selects a stretch of time for all plots, an up or down drag a height for that plot, and a diagonal drag both. **Esc** cancels it.
- **Zoom back** (Backspace) undoes the last selection, one at a time.
- **Scroll** to zoom in time. **Drag with the right button,** or with Shift, to move through time. Dragging the time labels does the same. All plots move together.
- **Double-click** to see the whole run, with that plot's height fitted again. Home only shows the whole run.
- **Click a segment** in the bar above the temperature to zoom to it. Click it again to see everything.
- **Point** at a time to read every plot there. Each plot has its own time labels.
- **The height** follows one rule in every plot: it fits all curves and targets in view, with a small margin.
- **Scroll over the numbers on the left** to zoom in height, and **drag** them to move up or down. The plot then keeps your height until you double-click the numbers or press *Fit* in its title.

Three checkboxes change the rule. The window remembers them.

| Checkbox | Where | Does |
|---|---|---|
| Ignore heat-up | Toolbar, View menu | Fits every plot to what comes after the heat-up, to show the small errors there. The heat-up ends when the bath stays within 0.25 °C of its target, so an overshoot is part of it. If nothing else is in view, it counts after all. |
| Keep zero in view | Error | Always includes 0 °C |
| 0 to 100 % | Heater duty | Always includes the full range of the heater |

## Panels

Every panel can be dragged to another place, onto another panel to make tabs, or out of the window. The ❐ button, or a double-click on the title, detaches a panel and puts it back. **View** lists all panels, and has **Reset layout**. The window remembers your layout.

**For taller plots,** drag the edge below them down to the tabs, or press ▾ in a lower panel's title. A click on ▴ or on another tab opens the panels again. A larger window gives all its extra room to the plots.

On WSL, a detached panel may refuse to be dragged back into the window. Use its ❐ button.

**View > Theme** chooses light, dark, or whatever the system uses.

## How it is built

The code is in `src/bathsim/gui/` and uses only `bathsim.api`.

| Module | Does |
|---|---|
| `workbench.py` | Holds the open file and its [`Session`](session.md), and tells the panels about changes |
| `window.py` | Panels, menus, layout |
| `settings_panel.py`, `widgets.py`, `ranges.py` | The settings and their sliders, made from `Session.settings` |
| `recipe_table.py`, `segments.py` | The recipe table, and the list operations behind it |
| `runs_panel.py`, `scores_panel.py`, `compare.py` | The tables below the plots, and what they compare |
| `messages_panel.py`, `messages.py` | The list of problems, and reading compiler errors |
| `filewatch.py`, `editor.py` | Noticing a saved file, and opening one in your editor |
| `model_check.py`, `model_check_panel.py` | Running every model in the background, and the table |
| `real_log.py`, `real_log_panel.py`, `export.py` | Comparing with a log, and writing pictures |
| `edits.py` | Changes that involve several values, such as another kind of target |
| `plots.py`, `segment_bar.py`, `traces.py` | The plots, the bar above them, and the numbers they draw |
| `theme.py` | Colors |

Panels only talk to the workbench, never to each other. Runs, curves and scores are worked out on background threads, so the window doesn't freeze.

**From a slider to the screen,** a change to the 3-day recipe takes about 0.15 s (cloud Linux machine). Four things keep it that short:

- The window checks each change once. While a run is going it only collects changes, because just the newest is run next.
- Scores take about as long as the run. They start when nothing has changed for 0.1 s.
- Curves are 1 pixel wide. Qt draws wider ones about 20 times slower. Exported pictures have thicker lines.
- Python lets only one thread at a time run Python code. So the less the background threads do in Python, the smoother the window.
