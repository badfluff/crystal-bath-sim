# Model reference

| Model | Description |
|---|---|
| [`empirical_fopdt`](empirical_fopdt.md) | First-order-plus-dead-time fit. Fits this plant poorly (RMS 0.58 °C on session 5). Use for comparison with tuning rules, not for controller design. |
| [`empirical_sopdt`](empirical_sopdt.md) | Default data-driven model: two lags (plate about 3 min, water about 1.8 h) plus a short delay, fitted to logs. Ships with constants from session 5. |
| [`theoretical_1node`](theoretical_1node.md) | Teaching and test baseline: one heat capacity, one loss resistance, heater straight into the water. Has a closed-form solution. |
| [`theoretical_3node`](theoretical_3node.md) | Same beaker and plate on an open bench: they lose heat to the room directly (no tote). Also shows how much the tote matters. |
| [`theoretical_4node`](theoretical_4node.md) | Default physics model. Full lumped energy balance for the beaker-on-hot-plate-inside-a-closed-tote setup. |
