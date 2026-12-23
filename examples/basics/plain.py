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
    costs = {
        "Items": quantity.value * 10,
        "Shipping": shipping.value or 0,
        "Gift wrap": 3 * gift_wrap.value,
    }
    result = f"Total: ${sum(costs.values())}"
    result
    return (costs,)


@app.cell
def _(costs):
    import matplotlib.pyplot as plt

    _fig, _ax = plt.subplots(figsize=(5, 2))
    _ax.barh(list(costs), list(costs.values()))
    _ax.set_xlabel("Cost ($)")
    _fig
    return


if __name__ == "__main__":
    app.run()
