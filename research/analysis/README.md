# Analysis scripts (rough constants, 21 Dec 2026)

Throwaway scripts behind plan/models/model-B-rough-constants.md. Run from this folder, in order:

1. `python conv.py`: normalizes every CSV in ../data/ into viewer/data/*.json (seconds from start, temperature, target, duty, PID terms).
2. `python fit.py`: hand-read numbers (heating slope, tangent intercept, cooling slopes).
3. `python fit2.py`: fits B1 (FOPDT) and B2 (SOPDT, theta grid) to session 5; saves s5_so.npy / s5_fo.npy.
4. `python fit3.py`: theta sensitivity, session 4 check, validation logs.
5. `python fit4.py`: free refits of the other logs (diagnostic only).
6. `python figs.py`: writes the figures to ../plan/models/figures/.

`viewer/` is the source of the Bath log viewer page (index.html + data/). Needs numpy, scipy, matplotlib.
