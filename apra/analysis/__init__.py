"""Advanced research analysis (Stage I1): themes and trends, comparison with conditions, contradictions,
reported vs inferred gaps and experiment plans, all built on the Citation agent's verified facts."""
from apra.analysis.engine import (Analysis, Cite, Contradiction, Experiment, Gap, ResultRow, Theme, analyse,
                                  analyse_library)
from apra.analysis.render import render_markdown

__all__ = ["Analysis", "Cite", "Contradiction", "Experiment", "Gap", "ResultRow", "Theme", "analyse",
           "analyse_library", "render_markdown"]
