import dataclasses
import sys

import marimo as mo
from marimo._runtime.context import ContextNotInitializedError, get_context

help_flags = ["--help", "-h"]
interactive_flag = "--interactive"


@dataclasses.dataclass
class ParsedArgs:
    options: dict[str, list[str | None]]
    unexpected: list[str]
    raw_args: list[str] = dataclasses.field(default_factory=list[str])
    # Option still awaiting a value → the dash-leading token that followed it.
    # Lets validation suggest the `--option=value` form when that token was
    # probably meant as the value.
    dash_followers: dict[str, str] = dataclasses.field(default_factory=dict[str, str])

    def values_for(self, option: str) -> list[str | None]:
        return self.options.get(option, [])

    def value_for(self, option: str) -> str | None:
        values = self.values_for(option)
        return values[-1] if values else None

    def has(self, option: str) -> bool:
        return option in self.options

    @property
    def is_help(self) -> bool:
        return any(self.has(x) for x in help_flags)

    @property
    def is_interactive(self) -> bool:
        return self.has(interactive_flag)

    @classmethod
    def from_options(cls, args: list[str]) -> "ParsedArgs":
        """Parse a pre-tokenized list of options (no command name)."""

        options: dict[str, list[str | None]] = {}
        unexpected: list[str] = []
        dash_followers: dict[str, str] = {}
        prev = None
        for arg in args:
            is_negative_num = _is_negative_number_token(arg)
            if arg.startswith("-") and not (prev is not None and is_negative_num):
                if prev is not None:
                    dash_followers.setdefault(prev, arg)
                if "=" in arg:
                    key, value = arg.split("=", 1)
                    options.setdefault(key, []).append(value)
                    prev = None
                else:
                    options.setdefault(arg, []).append(None)
                    prev = arg
            elif prev is not None and prev.startswith("-"):
                options[prev][-1] = arg
                prev = None
            else:
                unexpected.append(arg)
        return cls(
            options=options,
            unexpected=unexpected,
            raw_args=args,
            dash_followers=dash_followers,
        )


@dataclasses.dataclass
class ParseState:
    """Shared mutable state between a Group and all its subgroups."""

    args: ParsedArgs
    validation_errors: dict[str, str] = dataclasses.field(
        default_factory=dict[str, str]
    )
    failed_validation: bool = False


def split_argv(args: list[str] | None) -> tuple[str, list[str]]:
    """Split argv-shaped input into (command, options)."""
    if args is None:
        args = _notebook_argv() if mo.running_in_notebook() else sys.argv
    cmd, *rest = args
    return cmd, rest


def _notebook_argv() -> list[str]:
    """The outermost notebook's argv: its file, then the arguments after `--`.

    Read from marimo's context rather than `sys.argv`, where every embedded
    notebook prepends its own file. The arguments are for the outermost
    notebook, so an embedded one gets only the command name.
    """
    try:
        ctx = get_context()
    except ContextNotInitializedError:
        return sys.argv[:1]
    embedded = ctx.parent is not None
    while ctx.parent is not None:
        ctx = ctx.parent
    # Without notebook arguments, argv can be that of the process serving the
    # notebook, such as uvicorn, whose options are not ours to parse.
    if embedded or not ctx.cli_args.to_dict():
        return ctx.argv[:1]
    return ctx.argv


def _is_negative_number_token(arg: str) -> bool:
    return (
        len(arg) > 1
        and arg[0] == "-"
        and arg[1] != "-"
        and (arg[1].isdigit() or (arg[1] == "." and len(arg) > 2 and arg[2].isdigit()))
    )
