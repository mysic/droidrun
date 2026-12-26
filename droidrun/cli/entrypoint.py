"""Lightweight CLI dispatcher that keeps the legacy stack off the main path."""

from __future__ import annotations

import sys


def _print_help() -> None:
    from droidrun import __version__

    print(
        f"Droidrun {__version__}\n\n"
        "Usage:\n"
        "  droidrun serve                       Start the backend control-plane TUI\n"
        "  droidrun control --help              Manage releases, results and exceptions\n"
        "  droidrun legacy --help               Explicitly access the retained legacy CLI\n\n"
        "The legacy LLM Agent CLI is not imported until 'droidrun legacy' is invoked."
    )


def cli() -> None:
    args = sys.argv[1:]
    if args and args[0] in {"serve", "tui"}:
        from droidrun.cli.tui import run_tui

        run_tui()
        return
    if args and args[0] == "control":
        from droidrun.control_plane.cli import cli as control_cli

        control_cli(args=args[1:], prog_name="droidrun control", standalone_mode=True)
        return
    if args and args[0] == "legacy":
        try:
            from droidrun.cli.main import cli as legacy_cli
        except ModuleNotFoundError as error:
            print(
                "Legacy Agent dependencies are not installed.\n"
                "Install them with: uv sync --extra legacy\n"
                "Or with: uv pip install --extra legacy -r pyproject.toml",
                file=sys.stderr,
            )
            raise SystemExit(2) from error

        legacy_cli(args=args[1:], prog_name="droidrun legacy", standalone_mode=True)
        return
    if args and args[0] == "--version":
        from droidrun import __version__

        print(__version__)
        return
    if not args or args[0] in {"--help", "-h"}:
        _print_help()
        return
    print(
        f"Unknown control-plane command: {args[0]}\n"
        "Run 'droidrun --help' or use 'droidrun legacy --help' for retained commands.",
        file=sys.stderr,
    )
    raise SystemExit(2)
