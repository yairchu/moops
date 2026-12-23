"""Capture a notebook's CLI output, including its `args.figure` images.

    capture_output.py OUT_DIR COMMAND...

Runs COMMAND in a pseudo-terminal posing as Kitty, so that moops draws figures
instead of omitting them. Writes the figures to OUT_DIR as figure0.png, ... and
the output (stdout and stderr) to OUT_DIR/report.md, with links to the figures
where they were drawn. Exits with COMMAND's exit status.

OUT_DIR must be new or empty, so that figures from different runs never mix.
Requires macOS or Linux.
"""

import base64
import fcntl
import os
import pathlib
import pty
import re
import struct
import sys
import termios

ROWS, COLUMNS = 50, 100


def run_in_kitty_pty(command: list[str]) -> tuple[bytes, int]:
    """Return the command's raw terminal output and its exit status."""
    stdin = os.dup(0)
    pid, fd = pty.fork()
    if pid == 0:
        try:
            # Only the output is a terminal: input still comes from our stdin.
            os.dup2(stdin, 0)
            size = struct.pack("HHHH", ROWS, COLUMNS, 0, 0)
            fcntl.ioctl(1, termios.TIOCSWINSZ, size)
            # Not TERM=xterm-kitty, which many machines have no terminfo entry for.
            os.environ["TERM"] = "xterm-256color"
            os.environ["KITTY_WINDOW_ID"] = "1"
            os.execvp(command[0], command)
        except OSError as error:
            os.write(2, f"{command[0]}: {error.strerror}\n".encode())
        finally:
            os._exit(127)
    chunks: list[bytes] = []
    while True:
        try:
            chunk = os.read(fd, 65536)
        except OSError:  # how Linux reports that the terminal was closed
            break
        if not chunk:
            break
        chunks.append(chunk)
    status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    # Report death by a signal the way shells do.
    return b"".join(chunks), 128 - status if status < 0 else status


def extract_figures(output: bytes) -> tuple[bytes, list[bytes]]:
    """Replace Kitty image sequences with Markdown links to figureN.png."""
    figures: list[bytes] = []
    payload = b""

    def replace_chunk(match: re.Match[bytes]) -> bytes:
        nonlocal payload
        payload += match[2]
        if b"m=1" in match[1].split(b","):  # more chunks of this image follow
            return b""
        figures.append(base64.b64decode(payload))
        payload = b""
        return b"\n![](figure%d.png)\n" % (len(figures) - 1)

    text = re.sub(rb"\x1b_G([^;\x1b]*);([^\x1b]*)\x1b\\", replace_chunk, output)
    return text, figures


def plain_text(output: bytes) -> bytes:
    """Drop terminal styling, padding and overwritten progress updates."""
    output = re.sub(rb"\x1b\].*?(?:\x07|\x1b\\)", b"", output, flags=re.DOTALL)
    output = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", output)
    output = re.sub(rb"\r+\n", b"\n", output)
    output = re.sub(rb"[^\n]*\r", b"", output)
    return re.sub(rb" +$", b"", output, flags=re.MULTILINE)


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    out_dir = pathlib.Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    if any(out_dir.iterdir()):
        print(f"{out_dir} is not empty; pass a new directory", file=sys.stderr)
        return 2

    output, status = run_in_kitty_pty(sys.argv[2:])
    text, figures = extract_figures(output)
    report = out_dir / "report.md"
    report.write_bytes(plain_text(text))
    print(f"exit status {status}, {len(figures)} figure(s)")
    print(report)
    for index, png in enumerate(figures):
        path = out_dir / f"figure{index}.png"
        path.write_bytes(png)
        print(path)
    return status


if __name__ == "__main__":
    sys.exit(main())
