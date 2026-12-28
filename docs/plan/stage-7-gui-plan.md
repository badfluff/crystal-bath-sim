# Stage 7 plan: the window

*Approved by Tommy on 25 Dec 2026, with movable panels. It replaces the tabled Stage 3c. The full plan with mockups is a [Claude doc](https://claude.ai/artifact/YHXsqhJxAVaVRqW7Fkg3N6); this page keeps the decisions. How to use the window: [gui.md](../gui.md).*

**Purpose:** find a controller that cools the bath smoothly, and keeps doing so when the model is a bit wrong. Change something, see the effect at once, compare with the best run so far.

## Decisions

| # | Question | Decision |
|---|---|---|
| G1 | Same controller on several models in the first version? | Yes |
| G2 | Editing recipes | A table. Dragging points on the plot may come later |
| G3 | Real logs in the first version? | Yes, as the last step |
| G4 | Layout | Panels that can be moved, detached and closed, with Qt's own docking |
| G5 | Scores always in view | Overshoot, settling time, 10 min rate error per ramp, reversals |

- Every slider has its own range and step, which the window remembers per controller or model.
- C++ files open in VS Code. The window watches the file and reruns when it is saved. There is no editor inside the window.
- There is a light and a dark theme.

## Steps, one pull request each

1. Window, movable panels, plots, themes
2. Settings and live runs
3. Recipe table and segment bar
4. Pinned runs and scores
5. Your own controller
6. Model check
7. Real logs and export
