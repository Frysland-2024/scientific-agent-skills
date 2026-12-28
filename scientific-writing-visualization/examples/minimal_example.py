"""Minimal reproducible example: SciencePlots + cmcrameri synthetic XRD curve."""
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import scienceplots  # noqa: F401
import cmcrameri.cm as cmc


def main():
    out = Path(__file__).resolve().parent / "demo_synthetic_xrd.png"
    plt.style.use(["science", "no-latex"])
    x = np.linspace(20.0, 50.0, 600)
    y = 0.25**2 / ((x - 31.5) ** 2 + 0.25**2) + 0.5 * (0.22**2 / ((x - 45.2) ** 2 + 0.22**2))
    fig, ax = plt.subplots(figsize=(4.5, 2.8))
    ax.plot(x, y, color=cmc.batlow(0.25), lw=1.4, label="Synthetic peak profile")
    ax.set_xlabel(r"$2\theta$ (deg)")
    ax.set_ylabel("Intensity (a.u.)")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(out, dpi=300)
    plt.close(fig)
    print(f"Saved {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
