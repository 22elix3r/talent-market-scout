"""Local CLI for Talent Market Scout: owner setup, interactive runs, samples, doctor & hygiene."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import typer
import uvicorn
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from scout.analysis.integrity import verify_brief_integrity
from scout.api.deps import check_free_disk_mb
from scout.contracts.brief import MarketBrief
from scout.exports.json_export import render_brief_json
from scout.exports.markdown_export import render_brief_markdown
from scout.exports.pdf_export import render_brief_pdf
from scout.graph.builder import build_scout_graph, make_initial_state
from scout.graph.state import GraphRuntimeDeps
from scout.providers.llm import build_model_client
from scout.settings import get_settings
from scout.storage.database import DatabaseManager
from scout.storage.repositories import (
    RepositoryError,
    create_one_time_setup_code,
    create_profile_direct,
    create_reviewer_invite,
    has_owner,
    list_reviewer_invites,
    purge_expired_data,
    reapply_post_restore_hygiene,
    recover_owner_password,
    revoke_reviewer_invite,
)
from scout.worker.main import run_worker_main
from scout.worker.runner import build_jobs_provider

app = typer.Typer(
    name="scout",
    help="Talent Market Scout — local human-in-the-loop LangGraph talent market research CLI.",
    no_args_is_help=True,
)
owner_app = typer.Typer(help="Local owner initialization and recovery commands.")
app.add_typer(owner_app, name="owner")
reviewer_app = typer.Typer(help="Owner-managed hosted reviewer invitation links.")
app.add_typer(reviewer_app, name="reviewer")

console = Console()


@owner_app.command("init")
def owner_init(
    username: str = typer.Option("", help="Optionally initialize owner directly with username."),
    password: str = typer.Option("", help="Optionally initialize owner directly with password."),
) -> None:
    """Generate a one-time setup code for the browser UI (or initialize owner directly)."""

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                if await has_owner(session):
                    console.print("[yellow]Local owner account is already initialized.[/yellow]")
                    return
                if username and password:
                    prof = await create_profile_direct(
                        session, username=username, password=password, is_owner=True
                    )
                    await session.commit()
                    console.print(
                        f"[green]Initialized local owner profile '{prof.username}' (id={prof.id}).[/green]"
                    )
                    return
                code = await create_one_time_setup_code(session)
                await session.commit()
                code_file = settings.scout_setup_code_file
                code_file.write_text(f"{code}\n", encoding="utf-8")
                os.chmod(code_file, stat.S_IRUSR | stat.S_IWUSR)
                console.print(
                    Panel.fit(
                        f"One-time setup code: [bold cyan]{code}[/bold cyan]\n"
                        f"Saved with mode 0600 to {code_file}.\n"
                        "Open http://127.0.0.1:8000 to create your local owner password.",
                        title="Talent Market Scout · Local Owner Setup",
                    )
                )
        finally:
            await db.close()

    asyncio.run(_run())


@owner_app.command("recover")
def owner_recover(
    username: str = typer.Option("owner", prompt=True),
    new_password: str = typer.Option(..., prompt=True, hide_input=True, confirmation_prompt=True),
) -> None:
    """Reset the local owner password and revoke all active sessions."""

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                prof = await recover_owner_password(session, username, new_password)
                await session.commit()
                console.print(
                    f"[green]Password updated for '{prof.username}' and all active sessions revoked.[/green]"
                )
        finally:
            await db.close()

    asyncio.run(_run())


@reviewer_app.command("create")
def reviewer_create(
    label: str = typer.Option("Recruiter review", help="Human label for this reviewer link."),
    max_live_runs: int | None = typer.Option(
        None,
        "--max-live-runs",
        help="Shared live-run cap across all openers of this link (0 = unlimited; omit for settings default).",
    ),
    ttl_hours: int = typer.Option(
        0,
        "--ttl-hours",
        help="Hours until the invitation and its reviewer sessions expire (0 = settings default).",
    ),
    max_sessions: int = typer.Option(
        0,
        "--max-sessions",
        help="Maximum distinct reviewer sessions allowed from this link (0 = settings default).",
    ),
) -> None:
    """Create an expiring, revocable one-click reviewer invitation link."""

    async def _run() -> None:
        settings = get_settings()
        eff_runs = (
            settings.scout_reviewer_default_max_live_runs
            if max_live_runs is None
            else max(0, max_live_runs)
        )
        eff_ttl = ttl_hours or settings.scout_reviewer_default_ttl_hours
        eff_sessions = max_sessions or settings.scout_reviewer_default_max_sessions
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                row, raw_token = await create_reviewer_invite(
                    session,
                    created_by_profile_id=None,
                    label=label,
                    max_live_runs=eff_runs,
                    ttl_hours=eff_ttl,
                    max_sessions=eff_sessions,
                )
                await session.commit()
        finally:
            await db.close()

        url = f"{settings.public_base_url_clean}/r/{raw_token}"
        note = (
            ""
            if settings.scout_reviewer_invites_enabled
            else "\n[yellow]Note: SCOUT_REVIEWER_INVITES_ENABLED is currently false; set it to true before sharing.[/yellow]"
        )
        budget_label = "Unlimited" if row.max_live_runs <= 0 else str(row.max_live_runs)
        console.print(
            Panel.fit(
                f"Invite ID: [bold]{row.id}[/bold]\n"
                f"Label: {row.label}\n"
                f"Shared live-run budget: {budget_label} · Max sessions: {row.max_sessions}\n"
                f"Expires (UTC): {row.expires_at.strftime('%Y-%m-%d %H:%M UTC')}\n\n"
                f"One-click reviewer link (shown once):\n[bold cyan]{url}[/bold cyan]{note}",
                title="Talent Market Scout · Reviewer Invitation",
            )
        )

    asyncio.run(_run())


@reviewer_app.command("list")
def reviewer_list() -> None:
    """List owner-managed reviewer invitations and shared live-run budget usage."""

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                rows = await list_reviewer_invites(session)
        finally:
            await db.close()

        now = datetime.now(UTC)
        table = Table(title="Talent Market Scout · Reviewer Invitations")
        table.add_column("Invite ID")
        table.add_column("Label")
        table.add_column("Status")
        table.add_column("Live runs")
        table.add_column("Sessions")
        table.add_column("Expires (UTC)")
        for r in rows:
            if r.revoked_at is not None:
                st = "[red]revoked[/red]"
            elif r.expires_at <= now:
                st = "[yellow]expired[/yellow]"
            else:
                st = "[green]active[/green]"
            table.add_row(
                r.id,
                r.label,
                st,
                f"{r.live_runs_used}/unlimited"
                if r.max_live_runs <= 0
                else f"{r.live_runs_used}/{r.max_live_runs}",
                f"{r.sessions_created}/{r.max_sessions}",
                r.expires_at.strftime("%Y-%m-%d %H:%M"),
            )
        console.print(table)

    asyncio.run(_run())


@reviewer_app.command("revoke")
def reviewer_revoke(
    invite_id: str = typer.Argument(..., help="Invite ID to revoke (e.g. inv_...)."),
) -> None:
    """Revoke a reviewer invitation and immediately invalidate all of its active sessions."""

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                try:
                    row = await revoke_reviewer_invite(session, invite_id)
                    await session.commit()
                except RepositoryError as exc:
                    console.print(f"[red]{exc.message}[/red]")
                    raise typer.Exit(code=1) from exc
                console.print(
                    f"[green]Revoked reviewer invitation '{row.id}' ({row.label}) "
                    "and invalidated all active reviewer sessions.[/green]"
                )
        finally:
            await db.close()

    asyncio.run(_run())


@app.command("run")
def cli_run(
    request_text: str = typer.Argument(..., help="Hiring request, e.g. 'Data Analyst, Bangalore'."),
    mode: str = typer.Option("offline_demo", help="Execution mode: offline_demo or live_research."),
    provider: str | None = typer.Option(
        None,
        "--provider",
        help="Live jobs provider when mode=live_research: adzuna or headcount_labs.",
    ),
    review: bool = typer.Option(
        False, "--review", help="Pause for search plan review before fetching."
    ),
    currency: str | None = typer.Option(
        None, help="Optional currency override (INR, USD, GBP, CAD, or AUD)."
    ),
    seniority: str = typer.Option("any", help="Optional seniority filter."),
    work_mode: str = typer.Option("any", help="Optional work mode (any, remote, hybrid, onsite)."),
    output_dir: Path | None = typer.Option(
        None, help="Optional directory to save JSON, MD and PDF."
    ),
) -> None:
    """Run the LangGraph Talent Market Scout agent interactively in your terminal."""

    async def _execute() -> MarketBrief:
        settings = get_settings()
        live_provider = (
            (provider or settings.scout_default_live_provider)
            if mode == "live_research"
            else None
        )
        jobs_provider = build_jobs_provider(mode, settings, live_provider=live_provider)
        model = build_model_client(mode, settings)
        graph = build_scout_graph(checkpointer=MemorySaver())

        async def _print_stage(stage: str, message: str, _detail: dict[str, Any]) -> None:
            console.print(f"[dim][{stage}][/dim] {message}")

        deps = GraphRuntimeDeps(
            provider=jobs_provider,
            model=model,
            settings=settings,
            emit_event=_print_stage,
        )
        run_id = f"cli_{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
        thread_id = f"thr_{run_id}"
        cfg: dict[str, Any] = {"configurable": {"thread_id": thread_id, "deps": deps}}

        constraints_map: dict[str, Any] = {
            "currency": currency,
            "seniority": seniority,
            "work_mode": work_mode,
        }
        if live_provider is not None:
            constraints_map["live_provider"] = live_provider

        init_state = make_initial_state(
            run_id=run_id,
            profile_id="cli-local",
            request_text=request_text,
            mode=mode,
            constraints=constraints_map,
            review_plan_before_search=review,
        )
        result = await graph.ainvoke(init_state, config=cfg)

        while "__interrupt__" in result:
            kind = result.get("pending_interrupt_kind")
            if kind == "clarification":
                answers: dict[str, str] = {}
                console.print("\n[bold yellow]Clarification needed before searching:[/bold yellow]")
                for q in result.get("questions", []):
                    opts = ", ".join(q.get("options", []))
                    console.print(f"\n[bold]{q['prompt']}[/bold]")
                    console.print(f"[dim]Options: {opts}[/dim]")
                    answers[q["question_id"]] = typer.prompt("Your answer")
                result = await graph.ainvoke(Command(resume={"answers": answers}), config=cfg)
            elif kind == "plan_review":
                plan = result.get("plan") or {}
                console.print(
                    Panel.fit(
                        json.dumps(plan, indent=2),
                        title="Proposed Search Plan",
                    )
                )
                approve = typer.confirm(
                    "Approve this search plan and fetch postings?", default=True
                )
                action = "approve" if approve else "cancel"
                result = await graph.ainvoke(
                    Command(resume={"plan_edit": {"action": action}}), config=cfg
                )
            else:
                break

        if result.get("brief") is None:
            console.print(
                f"[red]Run finished without a brief: {result.get('outcome')} — "
                f"{result.get('outcome_detail')}[/red]"
            )
            raise typer.Exit(code=1)

        brief = MarketBrief.model_validate(result["brief"])
        return brief

    brief = asyncio.run(_execute())
    integrity = verify_brief_integrity(brief)
    md = render_brief_markdown(brief)
    console.print("\n" + md)
    console.print(
        f"[green]Evidence integrity verified ({len(integrity.checks_run)}/{len(integrity.checks_run)} checks).[/green]"
        if integrity.passed
        else f"[red]Integrity discrepancies: {integrity.discrepancies}[/red]"
    )

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "brief.json").write_text(render_brief_json(brief), encoding="utf-8")
        (output_dir / "brief.md").write_text(md, encoding="utf-8")
        (output_dir / "brief.pdf").write_bytes(render_brief_pdf(brief))
        console.print(f"[green]Saved brief.json, brief.md and brief.pdf to {output_dir}[/green]")


@app.command("samples")
def generate_samples(
    mode: str = typer.Option(
        "offline_demo", help="Mode to generate samples: offline_demo or live_research."
    ),
    out_root: Path = typer.Option(
        Path("samples"), help="Output directory for clear/ and ambiguous/."
    ),
    clear_provider: str | None = typer.Option(
        None, help="Optional live provider override for clear/ (adzuna or headcount_labs)."
    ),
    ambiguous_provider: str | None = typer.Option(
        None, help="Optional live provider override for ambiguous/ (adzuna or headcount_labs)."
    ),
    redact_snippets: bool = typer.Option(
        False,
        "--redact-snippets",
        help="Omit raw snippet_excerpt text for public repository sample hygiene.",
    ),
) -> None:
    """Generate validated clear/ and ambiguous/ artifacts from the LangGraph agent."""

    def _strip_tracking_params(url: str | None) -> str | None:
        if not url:
            return url
        parts = urlsplit(url)
        blocked = {"utm_source", "utm_medium", "utm_campaign", "app_id", "app_key", "api_key"}
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False) if k.lower() not in blocked]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))

    def _apply_public_hygiene(brief: MarketBrief) -> MarketBrief:
        if not redact_snippets:
            return brief
        hygiene_note = (
            "Public repository sample hygiene: raw employer job descriptions and snippet excerpts "
            "were omitted from this published sample artifact while retaining extracted metrics, "
            "canonical skills, pay status, source attribution, and listing URLs."
        )
        redacted_postings = {
            pid: p.model_copy(
                update={
                    "snippet_excerpt": None,
                    "redirect_url": _strip_tracking_params(p.redirect_url),
                }
            )
            for pid, p in brief.evidence.postings.items()
        }
        assumptions = list(brief.run_notes.assumptions)
        if hygiene_note not in assumptions:
            assumptions.append(hygiene_note)
        return brief.model_copy(
            update={
                "evidence": brief.evidence.model_copy(update={"postings": redacted_postings}),
                "run_notes": brief.run_notes.model_copy(update={"assumptions": assumptions}),
            }
        )

    async def _gen() -> None:
        settings = get_settings()
        eff_clear_prov = (
            (clear_provider or settings.scout_default_live_provider)
            if mode == "live_research"
            else None
        )
        eff_amb_prov = (
            (ambiguous_provider or settings.scout_default_live_provider)
            if mode == "live_research"
            else None
        )
        prov_clear = build_jobs_provider(mode, settings, live_provider=eff_clear_prov)
        prov_amb = build_jobs_provider(mode, settings, live_provider=eff_amb_prov)
        model = build_model_client(mode, settings)
        graph = build_scout_graph(checkpointer=MemorySaver())
        deps_clear = GraphRuntimeDeps(provider=prov_clear, model=model, settings=settings)
        deps_amb = GraphRuntimeDeps(provider=prov_amb, model=model, settings=settings)
        fixed_as_of = (
            datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
            if mode == "offline_demo"
            else datetime.now(UTC)
        )

        # 1. Clear run: Data Analyst, Bangalore
        clear_dir = out_root / "clear"
        clear_dir.mkdir(parents=True, exist_ok=True)
        clear_constraints: dict[str, Any] = {}
        if eff_clear_prov is not None:
            clear_constraints["live_provider"] = eff_clear_prov
        st_clear = make_initial_state(
            run_id="sample_clear_bangalore",
            profile_id="sample-runner",
            request_text="Data Analyst, Bangalore",
            mode=mode,
            constraints=clear_constraints,
            as_of=fixed_as_of,
        )
        res_clear = await graph.ainvoke(
            st_clear,
            config={"configurable": {"thread_id": "sample_thr_clear", "deps": deps_clear}},
        )
        brief_clear = _apply_public_hygiene(MarketBrief.model_validate(res_clear["brief"]))
        clear_req: dict[str, Any] = {
            "request_text": "Data Analyst, Bangalore",
            "seniority": "any",
            "work_mode": "any",
            "currency": None,
            "mode": mode,
        }
        if eff_clear_prov is not None:
            clear_req.update(
                {
                    "live_provider": eff_clear_prov,
                    "source_name": brief_clear.scope.source_name,
                    "collected_at_utc": brief_clear.scope.collected_at_utc.isoformat(),
                    "llm_model_id": brief_clear.metadata.model_id,
                }
            )
        (clear_dir / "request.json").write_text(
            json.dumps(clear_req, indent=2) + "\n", encoding="utf-8"
        )
        (clear_dir / "qa.json").write_text("[]\n", encoding="utf-8")
        (clear_dir / "brief.json").write_text(render_brief_json(brief_clear), encoding="utf-8")
        (clear_dir / "brief.md").write_text(render_brief_markdown(brief_clear), encoding="utf-8")

        # 2. Ambiguous run: Engineer, Texas -> pause -> Software engineering + Austin
        amb_dir = out_root / "ambiguous"
        amb_dir.mkdir(parents=True, exist_ok=True)
        amb_as_of = fixed_as_of if mode == "offline_demo" else datetime.now(UTC)
        amb_constraints: dict[str, Any] = {}
        if eff_amb_prov is not None:
            amb_constraints["live_provider"] = eff_amb_prov
        st_amb = make_initial_state(
            run_id="sample_ambiguous_texas",
            profile_id="sample-runner",
            request_text="Engineer, Texas",
            mode=mode,
            constraints=amb_constraints,
            as_of=amb_as_of,
        )
        cfg_amb = {"configurable": {"thread_id": "sample_thr_amb", "deps": deps_amb}}
        paused = await graph.ainvoke(st_amb, config=cfg_amb)
        assert "__interrupt__" in paused, "Expected clarification interrupt on 'Engineer, Texas'"
        answer_by_field = {
            "role_discipline": "Software engineering",
            "location_scope": "Austin",
        }
        answers: dict[str, str] = {}
        for q in paused.get("questions") or []:
            qid = str(q.get("question_id") or "")
            field_name = str(q.get("field_name") or "")
            if field_name in answer_by_field and qid:
                answers[qid] = answer_by_field[field_name]
        if not answers:
            answers = dict(answer_by_field)
        res_amb = await graph.ainvoke(
            Command(resume={"answers": answers}),
            config=cfg_amb,
        )
        brief_amb = _apply_public_hygiene(MarketBrief.model_validate(res_amb["brief"]))
        amb_req: dict[str, Any] = {
            "request_text": "Engineer, Texas",
            "seniority": "any",
            "work_mode": "any",
            "currency": None,
            "mode": mode,
        }
        if eff_amb_prov is not None:
            amb_req.update(
                {
                    "live_provider": eff_amb_prov,
                    "source_name": brief_amb.scope.source_name,
                    "collected_at_utc": brief_amb.scope.collected_at_utc.isoformat(),
                    "llm_model_id": brief_amb.metadata.model_id,
                }
            )
        (amb_dir / "request.json").write_text(
            json.dumps(amb_req, indent=2) + "\n", encoding="utf-8"
        )
        (amb_dir / "qa.json").write_text(
            json.dumps(brief_amb.run_notes.qa_history, indent=2) + "\n", encoding="utf-8"
        )
        (amb_dir / "brief.json").write_text(render_brief_json(brief_amb), encoding="utf-8")
        (amb_dir / "brief.md").write_text(render_brief_markdown(brief_amb), encoding="utf-8")

        console.print(
            f"[green]Generated samples in {out_root}/clear and {out_root}/ambiguous (mode={mode}).[/green]"
        )

    asyncio.run(_gen())


@app.command("doctor")
def doctor() -> None:
    """Check local prerequisites, database readiness, disk space and mode config (no secrets shown)."""

    async def _check() -> None:
        settings = get_settings()
        table = Table(title="Talent Market Scout · Local Doctor")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail")

        free_mb = check_free_disk_mb(".")
        disk_ok = free_mb >= settings.scout_min_free_disk_mb
        table.add_row(
            "Local disk space",
            "[green]OK[/green]" if disk_ok else "[red]LOW[/red]",
            f"{free_mb:.0f} MB free (min {settings.scout_min_free_disk_mb} MB)",
        )
        table.add_row(
            "Default mode",
            "[green]OK[/green]",
            f"{settings.scout_default_mode} (live enabled={settings.scout_allow_live_research}, "
            f"default_live_provider={settings.scout_default_live_provider}, "
            f"llm_ready={settings.llm_credentials_configured}, "
            f"providers={settings.live_provider_readiness()})",
        )
        table.add_row(
            "Hosted reviewer flow",
            "[green]ENABLED[/green]"
            if settings.scout_reviewer_invites_enabled
            else "[dim]DISABLED[/dim]",
            f"public_base_url={settings.public_base_url_clean}, "
            f"cookie_secure={settings.scout_cookie_secure}, "
            f"allowed_hosts={sorted(settings.effective_allowed_hosts)}",
        )
        table.add_row(
            "Static UI build",
            "[green]OK[/green]"
            if (settings.scout_static_dir / "index.html").exists()
            else "[yellow]MISSING[/yellow]",
            str(settings.scout_static_dir),
        )

        db = DatabaseManager(settings=settings)
        try:
            db_ok, head = await db.check_ready()
            table.add_row(
                "PostgreSQL & Alembic",
                "[green]OK[/green]" if db_ok and head != "unmigrated" else "[red]NOT READY[/red]",
                f"reachable={db_ok}, migration={head}",
            )
            if db_ok:
                async with db.session() as session:
                    initialized = await has_owner(session)
                table.add_row(
                    "Local owner account",
                    "[green]INITIALIZED[/green]"
                    if initialized
                    else "[yellow]SETUP NEEDED[/yellow]",
                    "Run `scout owner init` if needed.",
                )
        finally:
            await db.close()

        console.print(table)

    asyncio.run(_check())


@app.command("purge-expired")
def cli_purge_expired() -> None:
    """Enforce snippet TTL, abandoned pause expiry and run retention."""

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                stats = await purge_expired_data(session)
                await session.commit()
                console.print(f"[green]Retention purge complete: {stats}[/green]")
        finally:
            await db.close()

    asyncio.run(_run())


@app.command("post-restore-hygiene")
def cli_post_restore_hygiene(
    tombstones_file: Path | None = typer.Option(
        None, help="Optional JSON file of deletion tombstones."
    ),
) -> None:
    """Revoke all sessions, cancel queued billable jobs and reapply deletions after DB restore."""

    tombstones = (
        json.loads(tombstones_file.read_text(encoding="utf-8"))
        if tombstones_file and tombstones_file.exists()
        else None
    )

    async def _run() -> None:
        settings = get_settings()
        db = DatabaseManager(settings=settings)
        try:
            async with db.session() as session:
                stats = await reapply_post_restore_hygiene(session, external_tombstones=tombstones)
                await session.commit()
                console.print(f"[green]Post-restore hygiene complete: {stats}[/green]")
        finally:
            await db.close()

    asyncio.run(_run())


@app.command("verify")
def cli_verify(
    brief_path: Path = typer.Argument(..., help="Path to a rendered MarketBrief JSON file."),
) -> None:
    """Independently verify that every metric in a saved brief JSON reconciles with its evidence."""
    if not brief_path.exists():
        console.print(f"[red]File not found: {brief_path}[/red]")
        raise typer.Exit(code=2)
    brief = MarketBrief.model_validate_json(brief_path.read_text(encoding="utf-8"))
    result = verify_brief_integrity(brief)
    if result.passed:
        console.print(
            f"[green]PASS[/green] {brief_path}: {len(result.checks_run)} independent checks passed "
            f"({result.verified_counts})."
        )
        return
    console.print(f"[red]FAIL[/red] {brief_path}:")
    for issue in result.discrepancies:
        console.print(f"  - {issue}")
    raise typer.Exit(code=1)


@app.command("api")
def cli_api(
    host: str = typer.Option("127.0.0.1", help="Bind host (loopback recommended)."),
    port: int = typer.Option(8000, help="Bind port."),
) -> None:
    """Start the FastAPI local server serving API + static Next.js UI."""
    uvicorn.run("scout.api.app:create_app", factory=True, host=host, port=port)


@app.command("worker")
def cli_worker() -> None:
    """Start the durable PostgreSQL LangGraph worker."""
    asyncio.run(run_worker_main())
