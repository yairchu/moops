"""Command-line entry point for plain and moops-enabled notebooks."""

from __future__ import annotations

import argparse
import ast
import asyncio
import math
import os
import queue
import shlex
import sys
from pathlib import Path
from typing import Any

from marimo._plugins.ui._core.ui_element import UIElement

from . import _terminal_graphics


def _uses_moops(path: Path) -> bool:
    for node in ast.walk(ast.parse(path.read_bytes())):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.split(".")[0] == "moops"
        ):
            return True
        if isinstance(node, ast.Import) and any(
            alias.name.split(".")[0] == "moops" for alias in node.names
        ):
            return True
    return False


def _numeric_type(widget: Any, args: dict[str, Any]) -> Any:
    bounds = [args["start"], args["stop"], args["step"], widget.value]
    integer = any(x is not None for x in bounds) and all(
        x is None or isinstance(x, int) for x in bounds
    )

    def parse(raw: str) -> int | float:
        value = int(raw) if integer else float(raw)
        if (
            not math.isfinite(value)
            or (args["start"] is not None and value < args["start"])
            or (args["stop"] is not None and value > args["stop"])
        ):
            raise argparse.ArgumentTypeError(f"{raw} outside widget range")
        return value

    return parse


def _option(widget: Any) -> dict[str, Any] | None:
    args = widget._component_args
    if args.get("disabled"):
        return None
    match widget._name:
        case "marimo-checkbox" | "marimo-switch":
            return {"action": argparse.BooleanOptionalAction}
        case "marimo-text" | "marimo-text-area":
            return {} if args.get("kind") != "password" else None
        case "marimo-radio" | "marimo-dropdown":
            return {"choices": args["options"]}
        case "marimo-multiselect":
            return {"choices": args["options"], "nargs": "*"}
        case "marimo-slider" | "marimo-number":
            if args.get("steps"):
                return {"choices": list(map(str, args["steps"]))}
            return {"type": _numeric_type(widget, args)}
        case _:
            return None


def _default(widget: Any) -> Any:
    if widget._name == "marimo-dropdown":
        return next(iter(widget._initial_value_frontend), None)
    if widget._name in ("marimo-radio", "marimo-multiselect"):
        return widget._initial_value_frontend
    return widget.value


def _prompt(flag: str, widget: Any, option: dict[str, Any]) -> Any:
    choices = option.get("choices")
    multiple = option.get("nargs") == "*"
    boolean = option.get("action") is argparse.BooleanOptionalAction
    hint = " [y/n]" if boolean else ""
    if choices is not None:
        hint = f" {choices!r}"
    if multiple:
        hint += " (space-separated, quote labels with spaces)"
    while True:
        raw = input(f"{flag}{hint} [default: {_default(widget)!r}]: ")
        if not raw:
            return None
        try:
            if boolean:
                match raw.strip().lower():
                    case "y" | "yes" | "true" | "1":
                        return True
                    case "n" | "no" | "false" | "0":
                        return False
                    case _:
                        raise ValueError("Enter y or n")
            if choices is not None:
                labels = shlex.split(raw) if multiple else [raw]
                if any(label not in choices for label in labels):
                    raise ValueError("Choose from the listed labels")
                return labels if multiple else raw
            return option.get("type", str)(raw)
        except (ValueError, argparse.ArgumentTypeError) as exc:
            print(exc, file=sys.stderr)


def _updates(
    parser: argparse.ArgumentParser, namespace: dict[str, Any], argv: list[str]
) -> dict[str, Any]:
    parser.add_argument(
        "--interactive",
        action="store_true",
        dest="_interactive",
        help="Prompt for omitted options (Enter keeps the default)",
    )
    widgets: dict[str, Any] = {}
    prompts: dict[str, tuple[str, dict[str, Any]]] = {}
    seen: set[str] = set()
    for name, element in sorted(namespace.items()):
        if name.startswith("_") or not isinstance(element, UIElement):
            continue
        widget = namespace[name]
        if widget._id in seen or (kwargs := _option(widget)) is None:
            continue
        seen.add(widget._id)
        flag = "--" + name.replace("_", "-")
        try:
            parser.add_argument(
                flag,
                dest=name,
                default=argparse.SUPPRESS,
                help=f"default: {_default(widget)!r}".replace("%", "%%"),
                **kwargs,
            )
        except argparse.ArgumentError as exc:
            parser.error(str(exc))
        widgets[name] = widget
        prompts[name] = flag, kwargs

    values = vars(parser.parse_args(argv))
    if values.pop("_interactive"):
        try:
            for name, (flag, option) in prompts.items():
                if name not in values:
                    value = _prompt(flag, widgets[name], option)
                    if value is not None:
                        values[name] = value
        except EOFError:
            pass  # Keep defaults for the remaining widgets.
        except KeyboardInterrupt:
            sys.exit("\nAborted.")
    updates: dict[str, Any] = {}
    for name, value in values.items():
        widget = widgets[name]
        if widget._name == "marimo-dropdown":
            value = [value]
        elif widget._name == "marimo-slider" and widget._component_args["steps"]:
            value = list(map(str, widget._component_args["steps"])).index(value)
        updates[widget._id] = value
    return updates


async def _run(path: Path, argv: list[str]) -> None:
    # Keep marimo's internal kernel dependencies out of script delegation.
    from marimo._ast.app import InternalApp
    from marimo._ast.load import load_app
    from marimo._config.config import DEFAULT_CONFIG
    from marimo._messaging.types import KernelStreams, NoopStream
    from marimo._runtime.commands import (
        AppMetadata,
        ExecuteCellCommand,
        UpdateUIElementCommand,
    )
    from marimo._runtime.kernel_lifecycle import KernelArgs, kernel_session
    from marimo._session.model import SessionMode
    from marimo._types.ids import UIElementId  # pyright: ignore[reportMissingTypeStubs]

    parser = argparse.ArgumentParser(prog=f"moops run {path}", allow_abbrev=False)
    sys.path.insert(0, str(path.resolve().parent))
    sys.argv = [str(path)]
    app = load_app(path)
    if app is None:
        parser.error("Empty notebook")
    notebook = InternalApp(app)
    cells = notebook.cell_manager
    args = KernelArgs(
        streams=KernelStreams(
            stream=NoopStream(), stdout=None, stderr=None, stdin=None
        ),
        debugger=None,
        configs=cells.config_map(),
        app_metadata=AppMetadata({}, {}, notebook.config, filename=str(path.resolve())),
        user_config=DEFAULT_CONFIG,
        mode=SessionMode.RUN,
        control_queue=queue.Queue(),
        set_ui_element_queue=queue.Queue(),
        virtual_file_storage=None,
    )
    figures: dict[str, Any] = {}

    def capture(cell: Any, _context: Any, run_result: Any) -> None:
        # A rerun may replace a plot with text or no output at all.
        figures[cell.cell_id] = _terminal_graphics.figure_from_output(run_result.output)

    graphics = _terminal_graphics.prepare()
    with kernel_session(args) as (kernel, _):
        if graphics:
            kernel._hooks.add_post_execution(capture)  # pyright: ignore[reportPrivateUsage]
        await kernel.run(
            [ExecuteCellCommand(cid, code) for cid, code in cells.code_map().items()]
        )
        updates = _updates(parser, kernel.globals, argv)
        if updates:
            await kernel.set_ui_element_value(
                UpdateUIElementCommand(
                    [UIElementId(key) for key in updates], list(updates.values())
                ),
                notify_frontend=False,
            )
        for cell in kernel.graph.cells.values():
            if cell.exception is not None:
                raise cell.exception
        if kernel.errors:
            parser.error(str(kernel.errors))
        result = kernel.globals.get("result")
        result_figure = _terminal_graphics.figure_from_output(result)
        if graphics:
            for cid in cells.cell_ids():
                if figures.get(cid) is not None:
                    _terminal_graphics.display(figures[cid])
            if result_figure is not None and not any(
                fig is result_figure for fig in figures.values()
            ):
                _terminal_graphics.display(result_figure)
        if "result" in kernel.globals and result_figure is None:
            print(result)


def main() -> None:
    parser = argparse.ArgumentParser(prog="moops")
    run = parser.add_subparsers(required=True).add_parser(
        "run",
        help="Run a marimo notebook",
        description="Plain notebooks execute with defaults even for --help.",
    )
    run.add_argument("--mode", choices=["auto", "plain", "moops"], default="auto")
    run.add_argument("notebook", type=Path)
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    path = options.notebook
    if not path.is_file():
        run.error(f"No such notebook: {path}")
    if options.mode == "moops" or (options.mode == "auto" and _uses_moops(path)):
        os.execv(
            sys.executable, [sys.executable, str(path.resolve()), *options.arguments]
        )
    asyncio.run(_run(path, options.arguments))


if __name__ == "__main__":
    main()
