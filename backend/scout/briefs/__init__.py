"""Brief revision management, anchored human corrections and audience projections."""

from scout.briefs.projections import (
    build_export_preview,
    project_brief_for_audience,
)
from scout.briefs.revisions import (
    apply_human_corrections_and_recompute,
    compute_revision_diff,
)

__all__ = [
    "apply_human_corrections_and_recompute",
    "build_export_preview",
    "compute_revision_diff",
    "project_brief_for_audience",
]
