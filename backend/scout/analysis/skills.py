"""Versioned canonical skill taxonomy, alias mapping and source-span verifier."""

from __future__ import annotations

import re

from scout.contracts.graph_io import SkillSpan

# Versioned alias table -> canonical display name.
# Java and JavaScript are strictly separated via regex word-boundary matching.
SKILL_ALIASES: dict[str, str] = {
    # Databases & Data
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "psql": "PostgreSQL",
    "sql": "SQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "redis": "Redis",
    "snowflake": "Snowflake",
    "bigquery": "BigQuery",
    "redshift": "Amazon Redshift",
    "dbt": "dbt",
    "airflow": "Apache Airflow",
    "apache airflow": "Apache Airflow",
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "pyspark": "Apache Spark",
    "kafka": "Apache Kafka",
    "apache kafka": "Apache Kafka",
    "data modeling": "Data Modeling",
    "etl": "ETL",
    # BI & Analytics
    "power bi": "Power BI",
    "powerbi": "Power BI",
    "tableau": "Tableau",
    "looker": "Looker",
    "excel": "Excel",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "ga4": "Google Analytics 4",
    "google analytics": "Google Analytics",
    "google analytics 4": "Google Analytics 4",
    "a/b testing": "A/B Testing",
    "ab testing": "A/B Testing",
    "statistics": "Statistics",
    "statistical modeling": "Statistics",
    "r": "R",
    # Programming Languages (Java != JavaScript!)
    "python": "Python",
    "java": "Java",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "ecmascript": "JavaScript",
    "typescript": "TypeScript",
    "ts": "TypeScript",
    "go": "Go",
    "golang": "Go",
    "rust": "Rust",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "scala": "Scala",
    "kotlin": "Kotlin",
    "swift": "Swift",
    "ruby": "Ruby",
    "php": "PHP",
    "llvm": "LLVM",
    # Web & Backend Frameworks
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "next.js": "Next.js",
    "nextjs": "Next.js",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "node": "Node.js",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "spring boot": "Spring Boot",
    "spring": "Spring Boot",
    "graphql": "GraphQL",
    "rest api": "REST APIs",
    "rest apis": "REST APIs",
    "microservices": "Microservices",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    # Cloud & DevOps
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud",
    "google cloud": "Google Cloud",
    "azure": "Microsoft Azure",
    "microsoft azure": "Microsoft Azure",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "k8s": "Kubernetes",
    "terraform": "Terraform",
    "linux": "Linux",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "git": "Git",
    # ML / AI
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "machine learning": "Machine Learning",
    "llm": "LLMs",
    "llms": "LLMs",
    "nlp": "NLP",
    # Non-technical & GTM skills
    "salesforce": "Salesforce",
    "hubspot": "HubSpot",
    "crm": "CRM",
    "saas": "SaaS",
    "qbrs": "QBRs",
    "qbr": "QBRs",
    "forecasting": "Forecasting",
    "stakeholder management": "Stakeholder Management",
    "client onboarding": "Client Onboarding",
    "renewals": "Renewals",
    "negotiation": "Negotiation",
    "communication": "Communication",
    "reporting": "Reporting",
    "gaap": "GAAP",
    "financial modeling": "Financial Modeling",
    "agile": "Agile",
    "scrum": "Scrum",
    "jira": "Jira",
    "figma": "Figma",
}

# Precompile exact boundary patterns sorted longest-first to avoid partial shadows (e.g. JavaScript vs Java)
_COMPILED_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = []
for _alias, _canonical in sorted(SKILL_ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True):
    # Special handling for symbols like C++, C#, Next.js, Node.js, A/B testing, CI/CD
    escaped = re.escape(_alias)
    pattern = re.compile(
        rf"(?<![A-Za-z0-9_+#.])(?<!\.[A-Za-z0-9]){escaped}(?![A-Za-z0-9_+#])(?!\.[A-Za-z0-9])",
        re.IGNORECASE,
    )
    _COMPILED_PATTERNS.append((_alias, _canonical, pattern))


def canonicalize_skill(raw_skill: str) -> str:
    """Normalize a raw skill string using the versioned alias table."""
    cleaned = re.sub(r"\s+", " ", raw_skill).strip()
    if not cleaned:
        return ""
    lower = cleaned.lower()
    if lower in SKILL_ALIASES:
        return SKILL_ALIASES[lower]
    return cleaned


def span_exists_in_text(quoted_span: str, source_text: str) -> bool:
    """Verify a model-quoted skill span literally exists in the title or snippet."""
    span = quoted_span.strip()
    if not span or not source_text:
        return False
    escaped = re.escape(span)
    # Enforce word boundaries when span starts/ends with alphanumeric characters
    prefix = r"(?<![A-Za-z0-9_])" if span[0].isalnum() else ""
    suffix = r"(?![A-Za-z0-9_])" if span[-1].isalnum() else ""
    return re.search(f"{prefix}{escaped}{suffix}", source_text, re.IGNORECASE) is not None


def verify_skill_spans(
    spans: list[SkillSpan],
    title: str,
    snippet: str,
) -> list[SkillSpan]:
    """Verify every quoted skill span against source text and deduplicate by canonical skill."""
    verified: list[SkillSpan] = []
    seen_canonical: set[str] = set()

    for span in spans:
        source_text = title if span.source_field == "title" else snippet
        # Allow fallback check in the other field if model mis-tagged source_field
        in_primary = span_exists_in_text(span.quoted_span, source_text)
        in_other = span_exists_in_text(
            span.quoted_span, snippet if span.source_field == "title" else title
        )
        if not (in_primary or in_other):
            continue

        # Guard against "Java" false match when quoted span is actually "JavaScript"
        canonical = canonicalize_skill(span.raw_mention)
        if not canonical:
            continue
        if canonical == "Java" and "javascript" in span.quoted_span.lower():
            continue

        if canonical in seen_canonical:
            continue
        seen_canonical.add(canonical)
        verified.append(
            span.model_copy(
                update={
                    "canonical_skill": canonical,
                    "verified_in_source": True,
                    "source_field": (
                        span.source_field
                        if in_primary
                        else ("snippet" if span.source_field == "title" else "title")
                    ),
                }
            )
        )
    return verified


def extract_verified_skills_from_text(title: str, snippet: str) -> list[SkillSpan]:
    """Deterministically extract verified canonical skills with literal spans from title/snippet."""
    found: list[SkillSpan] = []
    seen_canonical: set[str] = set()

    for field_name, text in (("title", title or ""), ("snippet", snippet or "")):
        if not text:
            continue
        for _alias, canonical, pattern in _COMPILED_PATTERNS:
            # Skip ambiguous single-letter "R" unless clearly listed alongside analytics skills
            if canonical == "R" and not re.search(r"\b(?:R|RStudio)\b", text):
                continue
            if canonical == "R" and not any(
                k in text.lower() for k in ("python", "sql", "statistics", "analytics", "data")
            ):
                continue
            if canonical in seen_canonical:
                continue
            match = pattern.search(text)
            if match:
                # Extra guard: never match 'Java' inside 'JavaScript'
                if canonical == "Java":
                    end_idx = match.end()
                    if text[end_idx : end_idx + 6].lower().startswith("script"):
                        continue
                seen_canonical.add(canonical)
                found.append(
                    SkillSpan(
                        raw_mention=match.group(0),
                        quoted_span=match.group(0),
                        source_field=field_name,  # type: ignore[arg-type]
                        canonical_skill=canonical,
                        verified_in_source=True,
                    )
                )
    return found
