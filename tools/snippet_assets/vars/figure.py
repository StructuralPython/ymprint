"""A matplotlib figure for the _matplotfig example."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

x = np.linspace(0, 6.0, 100)
fig, ax = plt.subplots(figsize=(6, 2.4))
ax.fill_between(x, 12.5 * x * (6 - x) / 2, color="#F2A541", alpha=0.3)
ax.plot(x, 12.5 * x * (6 - x) / 2, color="#0E2238")
ax.invert_yaxis()
ax.set_xlabel("x (m)")
ax.set_ylabel("M (kN·m)")
fig.tight_layout()
VARS = {"fig": fig}
