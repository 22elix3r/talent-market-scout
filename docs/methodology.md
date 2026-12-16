# Talent Market Scout — Analytical Methodology

Every statistic in Talent Market Scout is calculated deterministically in pure Python (`backend/scout/analysis/`) from normalized, source-linked job postings. The language model interprets user intent, selects bounded search tool calls, extracts quoted skill/pay spans, and drafts narrative phrasing from server fact IDs — it never calculates numbers or invents evidence.

## 1. Normalization, Deduplication & Reconciliation

1. **Normalization:** Preserve raw display strings (`title_raw`, `employer_raw`, `location_raw`) alongside normalized matching keys. Sanitize HTML and control characters from snippets. Normalize India/US location aliases (`Bangalore → Bengaluru`, `Bombay → Mumbai`, `NYC → New York`, `SF → San Francisco`) and preserve both original and canonical strings.
2. **Deduplication:** Collapse exact `(provider, provider_id)` duplicates first. Across different provider IDs, collapse **only** high-confidence repeats matching non-empty normalized employer + normalized title + normalized location + identical non-empty snippet SHA-256 fingerprint, retaining all source IDs and the newest representative so distinct openings at a common employer are never merged.
3. **Hard Constraints & Relevance Filtering:** Reject explicit date, work-mode, and incompatible seniority conflicts deterministically; classify role relevance against the **original** hiring intent even after bounded expansions.
4. **Strict Reconciliation Invariant:** Every brief enforces:
   - `raw_rows_fetched == invalid_rows_dropped + duplicate_rows_collapsed + unique_candidates`
   - `unique_candidates == relevant + excluded + uncertain + unprocessed`

## 2. Metric Definitions

| Dimension | Formula & Safeguards |
|---|---|
| **Demand** | Unique confirmed relevant postings `N`, trailing 7-day and 30-day counts over valid-date denominator, distinct known employers, missing employer count, and top 5 employers (count descending, alphabetical tie-break). Labelled as observed job ads, never total open headcount. |
| **Pay Disclosure** | `D / N` where `D` counts ads with explicit employer-disclosed pay. Normalizes boolean/string/numeric `salary_is_predicted` flags (`"1"`, `1`, `True`). Provider-predicted estimates are excluded from **both** `D` and `P` unless an independent explicit pay mention exists in the snippet. |
| **Comparable Annual Pay** | Single currency (`INR` or `USD`) and annual period. Fixed pay or midpoint `(min + max) / 2` of a complete range. Explicit monthly amounts annualized `× 12`; full-time hourly rates annualized `× 2,080` (40h/wk × 52w, disclosed). Excludes one-sided bounds, inverted ranges (`min > max`), nonpositive values, unresolved pay periods (never inferred from magnitude), incompatible currencies, and ambiguous part-time hourly rates. |
| **Distribution** | Sort one annual value per comparable posting `P`. Linear interpolation at rank `(P - 1) × q` for `q ∈ {0.25, 0.50, 0.75}` without intermediate rounding. Display amounts round half-up (`Decimal` `ROUND_HALF_UP` in Python, `Math.round` in TypeScript) so UI tiles, summaries, Markdown, and PDFs always show identical figures. `P = 0`: `"No comparable pay disclosed"`. `1 ≤ P ≤ 4`: descriptive only, withhold recommended range. `P ≥ 5`: recommend P25–P75 band (flagged directional when confidence is Low). |
| **Skills** | Accept only spans verified verbatim in the supplied title or snippet. Canonicalize via versioned taxonomy (`TAXONOMY_VERSION`, e.g., `Postgres → PostgreSQL`, `k8s → Kubernetes`), keeping `Java` and `JavaScript` strictly separate. Count each canonical skill once per posting over analyzed postings with usable text, reporting text coverage over `N` and snippet lower-bound caveat. |

## 3. Per-Insight Confidence & Caps

Each insight computes its own confidence tag from support count `S`, eligible denominator, usable field coverage ratio, and stability:

- **High:** `S ≥ 30`, coverage `≥ 70%`, no material quality conflict, and stable across disjoint query variants.
- **Medium:** `S ≥ 10`, coverage `≥ 40%`, no severe quality issue.
- **Low:** All other cases, severe quality issues, or query-variant instability.

**Caps & Downgrades:**
- Snippet-derived skill findings are capped at **Medium**.
- Partial runs (one or more failed provider pages **or** one or more unprocessed postings) cap **every** confidence tag — insights, skills, and hiring outlook — at **Medium**, enforced at calculation time and verified by `scout verify`.
- **Instability check:** If two disjoint query variants each have `≥ 10` comparable ads and differ by `> 25%` in pay median relative to the pooled median, or `> 20` percentage points in a skill share, the affected finding is downgraded to **Low** with an explicit explanation.

## 4. Hiring Outlook (Strictly Trailing 30 Days)

Evaluated strictly on trailing 30-day employer activity relative to the run's fixed `as_of` UTC timestamp (even when search expanded to 60 days). Every posting older than `as_of - effective_lookback_days` is excluded during normalization so a 30-day search never splits totals between relevant ads and trailing-30d ads.

To prevent day-to-day indexing jitter in 7-day sub-counts from flipping an established market between labels (e.g., 41 ads / 37 employers / 14 in 7d vs. 43 / 37 / 17 in the same week), the outlook label is a deterministic function of a composite **Demand Pressure Score (0–100)**:

```text
pressure_score = round(
    40.0 * min(n_30d / 50.0, 1.0)           # Monthly hiring volume (40% weight, saturates at 50 ads)
  + 40.0 * min(employers_30d / 25.0, 1.0)   # Distinct employer breadth (40% weight, saturates at 25 employers)
  + 20.0 * min(n_7d / 20.0, 1.0),           # 7-day freshness velocity (20% weight, saturates at 20 fresh ads)
  1,
)
```

Bounding 7-day freshness to 20 points means a ±3 posting swing shifts the score by at most ±3.0 points rather than tripping a binary gate.

- **Hard to fill:** `pressure_score ≥ 75.0` **and** `n_30d ≥ 25` **and** `employers_30d ≥ 10` (the employer floor prevents a single staffing agency posting dozens of ads from mimicking broad market scarcity).
- **Favourable:** `pressure_score ≤ 35.0`, `n_30d ≥ 10`, adequate coverage (`≥ 70%` employers & dates), and no truncated retrieval.
- **Competitive:** Middle band (`35.0 < pressure_score < 75.0`), or high-volume markets concentrated in fewer than 10 employers. When trailing-30d ads `< 10`, employer or date coverage `< 70%`, or pages failed, extremes are overridden with a **Low**-confidence planning default.
- **Zero Relevant Ads (`insufficient_evidence`):** Retains the schema-required `Competitive` planning default in the full assessment brief (marked `is_planning_default=true`), suppresses the unsupported outlook in client projections, withholds pay and skill recommendations, and blocks client handoff export.

## 5. Offline Replay & Comparison Guardrails

Every revision stores a SHA-256 `provenance_fingerprint` across schema, method, graph, prompt, taxonomy, provider contract, calculator, renderer versions, model ID, and normalized input hashes. Recomputing statistics from frozen normalized records spends zero tokens. Side-by-side brief comparison suppresses numeric deltas whenever method versions, modes, sources, currencies, lookback windows, or minimum comparable samples (`P ≥ 5`) are incompatible.
