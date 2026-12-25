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
        r = api.simulate(scenario)
        results[path.stem] = r
        T = r["T_probe"]
        print(
            f"{path.stem}: ends at {T[-1]:.2f} °C (target {r['setpoint'][-1]:.2f}), "
            f"range {T.min():.2f} to {T.max():.2f} °C, mean duty {100 * r['duty'].mean():.1f} %"
        )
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
        return _run(args)
    except ValidationError as exc:
        print("The scenario has problems:", file=sys.stderr)
        for issue in exc.issues:
            print(f"  {issue}", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
