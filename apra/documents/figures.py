"""Figures APRA draws itself for documents (Stage I1 part 3): the PRISMA 2020 flow diagram of a systematic
review and the Gantt chart of a proposal's work plan. Drawn with matplotlib into the document's folder,
print-friendly: black text, thin boxes, one series colour, hairline grid."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence, Tuple

INK = "#1a1a1a"
MUTED = "#5c5c5c"
SERIES = "#257de0"        # one series -> one colour, no legend (the axis names each phase)
GRID = "#e7e7e7"


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
                         "font.size": 9, "text.color": INK, "axes.edgecolor": MUTED})
    return plt


def prisma_flow(c: Dict[str, object], path: Path) -> Path:
    """PRISMA 2020 flow: identification -> screening -> retrieval -> included, exclusions on the right,
    papers from other methods (the user's own PDFs) joining at 'included'."""
    plt = _plt()
    from matplotlib.patches import FancyBboxPatch
    fig, ax = plt.subplots(figsize=(6.6, 6.4), dpi=200)
    ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off")

    def box(x, y, w, h, text, bold=False):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.2",
                                    fc="white", ec=INK, lw=0.8))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=8.2,
                fontweight="bold" if bold else "normal", wrap=True)

    def arrow(x1, y1, x2, y2):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="-|>", lw=0.8, color=INK))

    reasons = "".join(f"\n  {r} (n = {n})" for r, n in (c.get("exclusion_reasons") or []))
    srcs = ", ".join(c.get("sources") or []) or "scholarly indexes"
    L, W, R, RW, H = 3, 52, 62, 35, 11
    rows = [86, 66, 46, 26, 4]
    box(L, rows[0], W, H, f"Records identified\n({srcs})\nn = {c['identified']}")
    box(R, rows[0], RW, H, f"Duplicates removed\nn = {c['duplicates_removed']}")
    box(L, rows[1], W, H, f"Records screened\n(title, abstract, relevance)\nn = {c['screened']}")
    box(R, rows[1] - 3, RW, H + 6, f"Records excluded\nn = {c['excluded']}{reasons}")
    box(L, rows[2], W, H, f"Passed screening n = {c['passed_screening']}\n"
                          f"shortlisted for the user n = {c['shortlisted']}\nreports sought n = {c['sought']}")
    box(R, rows[2], RW, H, f"Not retrieved\n(no permitted PDF)\nn = {c['not_retrieved']}")
    box(L, rows[3], W, H, f"Reports retrieved\nn = {c['retrieved']}")
    box(R, rows[3], RW, H, f"Retrieved, outside this\nreview's topic n = {c['retrieved_not_included']}")
    box(L, rows[4], W, H + 2, f"Studies included in this review\nn = {c['included']}\n"
                              f"(from the search {c['included_from_search']}, other methods {c['other_sources']})",
        bold=True)
    box(R, rows[4], RW, H + 2, f"Identified via other methods\n(papers already in the\nuser's library) "
                               f"n = {c['other_sources']}")
    for y0, y1 in zip(rows, rows[1:]):
        arrow(L + W / 2, y0, L + W / 2, y1 + H + (2 if y1 == rows[4] else 0))
    for y in rows[:4]:
        arrow(L + W, y + H / 2, R, y + H / 2)
    arrow(R, rows[4] + (H + 2) / 2, L + W, rows[4] + (H + 2) / 2)
    for y, lab in ((rows[0] + H / 2, "Identification"), ((rows[1] + rows[2] + H) / 2, "Screening"),
                   (rows[4] + H / 2, "Included")):
        ax.text(0.5, y, lab, rotation=90, ha="center", va="center", fontsize=7.5, color=MUTED)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def gantt(phases: Sequence[Tuple[str, int, int]], months: int, path: Path) -> Path:
    """Work plan: one thin rounded bar per phase (start..end month, inclusive), months on one axis."""
    plt = _plt()
    from matplotlib.patches import FancyBboxPatch
    n = len(phases)
    fig, ax = plt.subplots(figsize=(6.4, 0.42 * n + 0.9), dpi=200)
    for i, (name, a, b) in enumerate(phases):
        y = n - 1 - i
        ax.add_patch(FancyBboxPatch((a - 1 + 0.08, y - 0.22), (b - a + 1) - 0.16, 0.44,
                                    boxstyle="round,pad=0,rounding_size=0.12", fc=SERIES, ec="white", lw=2))
        ax.text(b + 0.1, y, f"M{a}" + (f"-M{b}" if b != a else ""), va="center", fontsize=7.5, color=MUTED)
    ax.set_yticks(range(n)); ax.set_yticklabels([p[0] for p in reversed(phases)], fontsize=8.5)
    ax.set_xticks([m - 0.5 for m in range(1, months + 1)])
    ax.set_xticklabels([f"M{m}" for m in range(1, months + 1)], fontsize=8)
    ax.set_xlim(0, months + 0.9); ax.set_ylim(-0.7, n - 0.3)
    ax.set_xticks(range(0, months + 1), minor=True)
    ax.grid(axis="x", which="minor", color=GRID, lw=0.6); ax.set_axisbelow(True)
    ax.tick_params(axis="both", which="both", length=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


PHASES: List[Tuple[str, int, int]] = [("Literature review and problem refinement", 1, 2),
                                      ("Data collection and baseline", 2, 3), ("Method development", 3, 5),
                                      ("Experiments and evaluation", 5, 7), ("Writing and review", 7, 8)]
