# Talent Market Scout — Deterministic Offline Evaluation Report

- **Generated (UTC):** `2026-12-13T13:20:35.183140+00:00`
- **Mode:** `offline_demo` (deterministic fixture datasets; live provider scores reported separately)
- **Versions:** schema `1.0.0` · method `2026.12.1` · graph `1.0.0` · prompt `1.0.0` · taxonomy `2026.12.1` · calculator `1.0.0`

## Summary Gate Matrix

| Check | Measured Result | Minimum Threshold | Status |
|---|---|---|---|
| Intent & clarification routing | 108/108 (100.0%), premature fetches=0 | >=95%, 0 premature fetches | PASS |
| Relevance precision / recall | P=100.0%, R=100.0% (n=320) | P>=95%, R>=90% | PASS |
| Canonical skill F1 | F1=100.0% (P=100.0%, R=100.0%) | F1>=85% | PASS |
| Compensation exact match | 15/15 (100.0%), predicted accepted=0 | 100%, 0 predicted accepted | PASS |
| Brief traceability (30 stratified briefs) | 30/30, fabricated=0 | 100%, 0 fabricated | PASS |

## Per-Market Breakdown (Relevance & Skills)

| Market | Sample Size | Relevance Precision | Relevance Recall | Skill F1 |
|---|---:|---:|---:|---:|
| `in` | 160 | 100.0% | 100.0% | 100.0% |
| `us` | 160 | 100.0% | 100.0% | 100.0% |

## Scope & Honest Limitations

- These scores measure the deterministic offline graph, taxonomy, compensation parser, and scripted extraction logic against frozen synthetic datasets.
- Live Adzuna + Claude accuracy and pay-disclosure rates on real job ads must be measured separately via `make eval-live` once API keys are configured.
