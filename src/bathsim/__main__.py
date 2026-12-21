"""Command-line entry point: ``python -m bathsim`` or ``bathsim``."""

import argparse

from bathsim import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bathsim",
        description="Simulator for temperature-controlled crystal growing in a water bath.",
    )
    parser.add_argument("--version", action="version", version=f"bathsim {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print(f"bathsim {__version__}: no commands yet (Stage 0 skeleton).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
