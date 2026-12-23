"""Render figures as inline terminal images via the Kitty graphics protocol.

This backs ``Group.figure``/``Group.graphics_supported``. It intentionally has
no top-level marimo or matplotlib import: notebook display is handled by the
caller, figures are accepted by duck-typing, and matplotlib is imported lazily
only when its backend needs configuring.
"""

from __future__ import annotations

import base64
import io
import os
import sys
import typing


def ensure_nongui_matplotlib() -> None:
    """Switch matplotlib off GUI backends for CLI figure rendering.

    Imports matplotlib if needed: when an app offloaded to a worker thread is
    the first to import it, the backend would be resolved in that thread,
    picking the GUI backend on macOS. A no-op when matplotlib is not
    installed. Notebook backends are not registered as interactive and are
    left untouched.
    """
    try:
        import matplotlib
        from matplotlib.backends.registry import BackendFilter, backend_registry
    except ImportError:
        return
    interactive = backend_registry.list_builtin(  # type: ignore[reportUnknownMemberType]
        BackendFilter.INTERACTIVE
    )
    if matplotlib.get_backend().lower() in {b.lower() for b in interactive}:
        matplotlib.use("agg")


def detect(
    env: typing.Mapping[str, str] | None = None,
    stream: typing.IO[str] | None = None,
) -> bool:
    """Best-effort detection of inline-image support for ``stream``.

    Returns ``False`` whenever stdout is not a terminal (piped or redirected),
    so escape sequences never leak into captured output. Terminal identification
    is by environment variable; this covers kitty, Ghostty, WezTerm, and
    Konsole, all of which speak the Kitty graphics protocol.
    """
    env = os.environ if env is None else env
    out = sys.stdout if stream is None else stream
    if out is None or not (hasattr(out, "isatty") and out.isatty()):
        return False
    term = env.get("TERM", "")
    term_program = env.get("TERM_PROGRAM", "").lower()
    return (
        "KITTY_WINDOW_ID" in env
        or "kitty" in term
        or term == "xterm-ghostty"
        or "GHOSTTY_BIN_DIR" in env
        or term_program in {"ghostty", "wezterm"}
        or "KONSOLE_VERSION" in env
    )


def prepare() -> bool:
    """Configure plotting only when the terminal can display the result."""
    if not detect():
        return False
    ensure_nongui_matplotlib()
    return True


def figure_from_output(output: typing.Any) -> typing.Any:
    """Recognize cell outputs without importing optional plotting libraries."""
    if isinstance(output, bytes) and output.startswith(b"\x89PNG\r\n\x1a\n"):
        return output
    pil = sys.modules.get("PIL.Image")
    if pil and isinstance(output, pil.Image):
        return output
    mpl = sys.modules.get("matplotlib.artist")
    if mpl:
        # pyplot.plot() returns a list of lines sharing a single figure.
        if isinstance(output, (list, tuple)) and output:
            items = typing.cast(typing.Sequence[typing.Any], output)
            first = items[0]
            if isinstance(first, mpl.Artist) and all(
                isinstance(item, mpl.Artist) and item.figure is first.figure
                for item in items
            ):
                return first.figure
        if isinstance(output, mpl.Artist):
            return typing.cast(typing.Any, output).figure
    return None


def display(fig: typing.Any, *, dpi: int | None = None) -> None:
    """Render one figure through the shared terminal graphics protocol."""
    emit(to_png(fig, dpi=dpi))


def to_png(fig: typing.Any, *, dpi: int | None = None) -> bytes:
    """Rasterize ``fig`` to PNG bytes by duck-typing common figure objects.

    Accepts raw PNG ``bytes`` (returned unchanged), a matplotlib ``Figure``
    (``savefig``), a matplotlib ``Axes`` (``get_figure``), or a PIL ``Image``
    (``save``).
    """
    if isinstance(fig, bytes):
        return fig
    buf = io.BytesIO()
    if hasattr(fig, "savefig"):  # matplotlib Figure
        fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
    elif hasattr(fig, "get_figure"):  # matplotlib Axes
        fig.get_figure().savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
    elif hasattr(fig, "save"):  # PIL Image
        fig.save(buf, format="PNG")
    else:
        raise TypeError(
            f"Don't know how to render {type(fig).__name__} to PNG; pass a "
            "matplotlib Figure/Axes, a PIL Image, or raw PNG bytes."
        )
    return buf.getvalue()


def kitty_sequence(png: bytes, *, cols: int | None = None) -> str:
    """Build the Kitty graphics APC sequence that transmits and displays a PNG.

    The base64-encoded payload is split into <=4096-byte chunks; every chunk
    but the last carries ``m=1`` (more data follows) and only the first chunk
    carries the image controls (``a=T`` transmit-and-display, ``f=100`` PNG,
    and an optional ``c=`` column count to scale into the cell grid).
    """
    payload = base64.standard_b64encode(png)
    step = 4096
    chunks = [payload[i : i + step] for i in range(0, len(payload), step)] or [b""]
    parts: list[str] = []
    for i, chunk in enumerate(chunks):
        controls = ["a=T", "f=100"] + ([f"c={cols}"] if cols else []) if i == 0 else []
        controls.append(f"m={1 if i < len(chunks) - 1 else 0}")
        parts.append(f"\033_G{','.join(controls)};{chunk.decode('ascii')}\033\\")
    return "".join(parts)


def emit(png: bytes, *, stream: typing.IO[str] | None = None) -> None:
    """Write ``png`` to ``stream`` as an inline image, if the terminal supports it.

    When unsupported, prints a one-line notice instead of writing a file:
    callers are expected to gate on ``graphics_supported`` and provide their own
    fallback (e.g. ASCII art) when they want one.
    """
    out = sys.stdout if stream is None else stream
    if out is not None and detect(stream=out):
        out.write(kitty_sequence(png) + "\n")
        out.flush()
    else:
        print(
            "[figure omitted: terminal has no inline-image support; "
            "gate with args.graphics_supported]"
        )
