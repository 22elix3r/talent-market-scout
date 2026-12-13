"""Validated JSON exporter with full permitted provenance and zero internal secrets."""

from __future__ import annotations

import json
from typing import Literal

from scout.briefs.projections import project_brief_for_audience
from scout.contracts.brief import MarketBrief


def render_brief_json(
    brief: MarketBrief,
    audience: Literal["assessment_full", "client_handoff"] = "assessment_full",
) -> str:
    """Serialize a validated, audience-projected MarketBrief to stable indented JSON."""
    projected = project_brief_for_audience(brief, audience)
    payload = projected.model_dump(mode="json")
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
