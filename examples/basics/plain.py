import marimo

__generated_with = "0.26.1"
app = marimo.App()


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    mo.md("""
    # Shipping estimate
    """)


@app.cell
def _(mo):
    quantity = mo.ui.slider(1, 20, value=2, label="Items")
    shipping = mo.ui.dropdown({"Standard": 5, "Express": 15}, value="Standard")
    gift_wrap = mo.ui.checkbox(label="Gift wrap")
    mo.vstack([quantity, shipping, gift_wrap])
    return gift_wrap, quantity, shipping


@app.cell
def _(gift_wrap, quantity, shipping):
    total = quantity.value * 10 + (shipping.value or 0) + 3 * gift_wrap.value
    result = f"Total: ${total}"
    result


if __name__ == "__main__":
    app.run()
