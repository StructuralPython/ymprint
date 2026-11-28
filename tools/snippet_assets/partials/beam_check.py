## Moment check
M_f = w * span**2 / 8  # kN·m
# hc: -i
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
x = np.linspace(0, span, 100)
fig, ax = plt.subplots(figsize=(6, 2.2))
ax.fill_between(x, w * x * (span - x) / 2, color="#F2A541", alpha=0.3)
ax.plot(x, w * x * (span - x) / 2, color="#0E2238")
ax.invert_yaxis()
ax.set_xlabel("x (m)")
ax.set_ylabel("M (kN·m)")
fig.tight_layout()
# hc: -s
