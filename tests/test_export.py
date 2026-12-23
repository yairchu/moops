import pathlib
import subprocess
import sys

_NOTEBOOK = """
import marimo

app = marimo.App()


@app.cell
def _():
    import moops

    args = moops.Group()
    return (args,)


@app.cell
def _(args):
    word = args.text(value="default", label="Word", help_text="A word")
    return (word,)


@app.cell
def _(args, word):
    args.interface(word)
    return


@app.cell
def _(word):
    print(f"word is {word.value}")
    return
"""


def test_marimo_export_applies_cli_args(tmp_path: pathlib.Path) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text(_NOTEBOOK)
    exported = tmp_path / "notebook.html"

    # marimo passes what follows "--" to the notebook, in its sys.argv.
    subprocess.run(
        [
            *(sys.executable, "-m", "marimo", "export", "html", str(notebook)),
            *("-o", str(exported), "--", "--word", "custom"),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )

    html = exported.read_text()
    assert "word is default" not in html
    assert "word is custom" in html
