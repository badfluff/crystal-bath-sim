"""Command line: ``bathsim run scenario.toml`` (or ``python -m bathsim run ...``)."""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from bathsim import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bathsim",
        description="Simulator for temperature-controlled crystal growing in a water bath.",
    )
    parser.add_argument("--version", action="version", version=f"bathsim {__version__}")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser(
        "run",
        help="simulate scenario files, then save a plot and the data",
        description="Simulate one to three scenario files. Saves one plot with all of them, "
        "plus the data and the scores of each as CSV.",
    )
    run.add_argument("scenarios", nargs="+", type=Path, metavar="scenario.toml")
    run.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="PATH=VALUE",
        dest="changes",
        help="change a value for this run, for example --set controller.params.Kp=0.04",
    )
    run.add_argument("--out", type=Path, default=Path("out"), help="output folder (default: out)")
    show = sub.add_parser(
        "settings",
        help="list every value a scenario file can set",
        description="List every adjustable value of a scenario: its path for --set, the value in "
        "effect, its range, and what it does. Values marked * are set in the file.",
    )
    show.add_argument("scenario", type=Path, metavar="scenario.toml")
    gui = sub.add_parser(
        "gui",
        help="open the window",
        description="Open the window, with a scenario file or with the last one used.",
    )
    gui.add_argument("scenario", type=Path, metavar="scenario.toml", nargs="?")
    return parser


def _parse_change(text: str) -> tuple[str, object]:
    path, sep, raw = text.partition("=")
    if not sep:
        raise ValueError(f"--set needs PATH=VALUE, got {text!r}")
    try:
        value = tomllib.loads(f"v = {raw}")["v"]
    except tomllib.TOMLDecodeError:
        value = raw  # a bare word, such as slow_pwm
    return path.strip(), value


def _run(args: argparse.Namespace) -> int:
    from bathsim import api

    if len(args.scenarios) > 3:
        raise ValueError("give at most three scenarios")
    if len({p.stem for p in args.scenarios}) < len(args.scenarios):
        raise ValueError("scenario files need different names, since outputs are named after them")
    changes = [_parse_change(c) for c in args.changes]
    results = {}
    for path in args.scenarios:
        scenario = api.load_scenario(path)
        for key, value in changes:
            scenario = scenario.with_value(key, value)
        r = api.simulate(scenario, progress=_show_progress(path.stem))
        results[path.stem] = r
        T = r["T_probe"]
        print(
            f"{path.stem}: ends at {T[-1]:.2f} °C (target {r['setpoint'][-1]:.2f}), "
            f"range {T.min():.2f} to {T.max():.2f} °C, mean duty {100 * r['duty'].mean():.1f} %"
        )
        print(f"{path.stem}: simulated in {r.meta['wall_time_s']:.2g} s")
    args.out.mkdir(parents=True, exist_ok=True)
    _print_metrics(results)
    for stem, r in results.items():
        print(f"saved {r.to_csv(args.out / f'{stem}.csv')}")
        print(f"saved {r.metrics().to_csv(args.out / f'{stem}_metrics.csv')}")
    try:
        import matplotlib
    except ImportError:
        print("no plot: matplotlib is missing. Run: uv run --extra plot bathsim run ...")
        return 0
    matplotlib.use("Agg")
    from bathsim.plotting import plot_closed_loop

    png = args.out / ("_vs_".join(results) + ".png")
    plot_closed_loop(results, title="Simulated: " + " vs ".join(results), path=png)
    print(f"saved {png}")
    return 0


def _show_progress(name: str):
    """A progress line for long runs, only when someone is watching the terminal."""
    if not sys.stderr.isatty():
        return None

    def show(fraction: float) -> None:
        end = "\r" + " " * 60 + "\r" if fraction >= 1 else ""
        print(f"\r{name}: {100 * fraction:3.0f} %{end}", end="", file=sys.stderr, flush=True)

    return show


def _settings(args: argparse.Namespace) -> int:
    from bathsim import api

    rows = []
    for s in api.describe(api.load_scenario(args.scenario)):
        value = "-" if s.value is None else s.value
        value = f"{value:g}" if isinstance(value, int | float) else str(value)
        if s.kind == "choice":
            limits = " | ".join(c or '""' for c in s.choices)
        elif s.min is not None and s.max is not None:
            limits = f"{s.min:g} to {s.max:g} {s.unit}"
        else:
            limits = s.unit
        rows.append((s.section, s.path, value + (" *" if s.is_set else ""), limits, s.doc))
    wide = max(len(r[1]) for r in rows)
    previous = rows[0][0]
    for section, path, value, limits, doc in rows:
        if section != previous:
            print()
        previous = section
        print(f"{path:<{wide}}  {value:<14}  {limits}".rstrip())
        print(f"{'':<{wide}}    {doc}")
    return 0


def _gui(args: argparse.Namespace) -> int:
    try:
        import pyqtgraph  # noqa: F401
        import PySide6.QtWidgets  # noqa: F401
    except ImportError as exc:
        print(f"The window can't start: {exc}", file=sys.stderr)
        print("Install what it needs with: uv sync --extra gui", file=sys.stderr)
        if sys.platform == "linux":
            print("On Linux and WSL also: sudo apt install libegl1 libxkbcommon0", file=sys.stderr)
        return 1
    from bathsim import gui

    return gui.main(args.scenario)


def _print_metrics(results: dict) -> None:
    from bathsim import api

    if len(results) > 1:
        try:
            print(f"\n{api.compare(results)}\n")
            return
        except ValueError:  # the targets differ too much for one table
            pass
    for stem, r in results.items():
        title = f"{stem}\n" if len(results) > 1 else ""
        print(f"\n{title}{r.metrics()}\n")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    from bathsim.core.issues import ValidationError

    try:
        return {"run": _run, "settings": _settings, "gui": _gui}[args.command](args)
    except ValidationError as exc:
        print("The scenario has problems:", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue}", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
