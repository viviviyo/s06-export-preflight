import numpy as np
import matplotlib.pyplot as plt


def make_figure():
    fig, ax = plt.subplots()
    x = np.linspace(0, 10, 100)
    ax.plot(x, np.sin(x), label="signal A")
    ax.plot(x, np.cos(x), label="signal B", linestyle="--")
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Intensity (a.u.)")
    ax.legend(frameon=False)
    return fig
