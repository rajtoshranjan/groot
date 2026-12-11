"""The `groot` command.

Client subcommands (ask, actions, confirm, ...) are thin: they talk to the
service and hold no logic. Maintenance subcommands (eval-mail, bakeoff, ...)
run the same components in-process.
"""

import argparse
import asyncio
import json
import shutil
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, get_args
from urllib.parse import urlsplit

import httpx2
from pydantic import ValidationError

from groot.api.auth import create_token, read_token
from groot.config import LOOPBACK_HOSTS, REPO_ROOT, Settings
from groot.core.events import JobName
from groot.domain.screen import ScreenCapture
from groot.errors import ConfigError, GrootError
from groot.memory.profile import PROFILE_TEMPLATE

RULEBOOK_EXAMPLE = REPO_ROOT / "config" / "rulebook.example.toml"
JOBS = get_args(JobName)


# Setup


def cmd_init(settings: Settings, _: argparse.Namespace) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.data_dir.chmod(0o700)
    if not settings.api_token_path.exists():
        create_token(settings.api_token_path)
        print(f"Created API token at {settings.api_token_path}")
    if not settings.profile_path.exists():
        settings.profile_path.write_text(PROFILE_TEMPLATE)
        print(f"Created {settings.profile_path}. Fill it in; it's loaded on every request.")
    if not settings.rulebook_path.exists() and RULEBOOK_EXAMPLE.exists():
        shutil.copyfile(RULEBOOK_EXAMPLE, settings.rulebook_path)
        print(f"Created {settings.rulebook_path}. Edit it before turning on mail.")
    print(f"Ready. Data lives in {settings.data_dir}")


def cmd_serve(settings: Settings, _: argparse.Namespace) -> None:
    import uvicorn

    from groot.api.app import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


def cmd_google_login(settings: Settings, _: argparse.Namespace) -> None:
    from groot.integrations.google.oauth import OAuthClient, login, required_scopes

    client = OAuthClient(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
        redirect_port=settings.google_redirect_port,
    )
    scopes = required_scopes(mail=settings.mail_enabled, holds=settings.holds_enabled)
    login(client, scopes, settings.google_token_path)
    print(f"Signed in with {', '.join(scopes)}.\nToken stored at {settings.google_token_path}")


def cmd_rules_check(settings: Settings, _: argparse.Namespace) -> None:
    from groot.servers.rules.rulebook.mail import load_mail_rulebook

    rulebook = load_mail_rulebook(settings.rulebook_path)
    if not rulebook.rules:
        print(f"No rules in {settings.rulebook_path}: only the safety rules apply.")
        return
    print(f"{settings.rulebook_path} is valid. Rules, first match wins:")
    for rule in rulebook.rules:
        fields = (
            ("senders", rule.senders),
            ("subject", rule.subject_contains),
            ("labels", rule.labels),
        )
        matches = "; ".join(f"{name}={', '.join(values)}" for name, values in fields if values)
        print(f"  {rule.name:<16}{rule.action.value:<9}{matches}")


def cmd_notify_test(settings: Settings, _: argparse.Namespace) -> None:
    from groot.notify.registry import build_notifier

    notifier = build_notifier(settings)
    if not notifier.enabled:
        raise ConfigError("no channel: set GROOT_NOTIFY_CHANNEL to macos, telegram or discord")
    asyncio.run(
        notifier.send("Groot test", "Briefings and alerts will arrive here. Nothing to do.")
    )
    print(f"Sent a test message through {notifier.name}.")


# Client commands: they talk to the running service


def cmd_ask(settings: Settings, args: argparse.Namespace) -> None:
    event: dict[str, object] = {
        "text": args.question,
        "client": args.client,
        "can_fill": args.fill,
        "new_conversation": args.new,
    }
    if args.screen:
        event["screen"] = _take_screen(args.screen)
    answer, proposals = _ask(settings, event, as_json=args.json)
    if args.speak:
        from groot.voice.speaker import speak

        spoken = answer
        if proposals:
            spoken += "\nI've proposed an action. Nothing runs until you confirm it."
        speak(spoken, voice=settings.voice_tts_voice)


def cmd_client_settings(settings: Settings, _: argparse.Namespace) -> None:
    """What the macOS helper needs to know, from the same .env as everything else.

    The helper starts the service, and OCP when Groot uses it, unless they are
    already running; with GROOT_SERVICE_URL set the service is elsewhere.
    """
    print(
        json.dumps(
            {
                "voice_locale": settings.voice_locale,
                "service_health_url": f"{settings.base_url}/health",
                "start_service": not settings.service_url,
                "ocp_health_url": _ocp_health_url(settings),
                "log_dir": str(settings.data_dir / "logs"),
                "tmp_dir": str(settings.data_dir / "tmp"),
            }
        )
    )


def _ocp_health_url(settings: Settings) -> str | None:
    """OCP's health check when the model is reached through it on this machine."""
    url = urlsplit(settings.compat_base_url)
    if settings.llm_provider != "openai_compatible" or url.hostname not in LOOPBACK_HOSTS:
        return None
    return f"{url.scheme}://{url.netloc}/health"


def _take_screen(path: Path) -> dict[str, Any]:
    """Read the helper's capture of the front window, then delete it at once."""
    try:
        return ScreenCapture.model_validate_json(path.read_bytes()).model_dump()
    except OSError as exc:
        raise GrootError(f"cannot read the screen capture: {exc.strerror}") from None
    except ValidationError as exc:
        raise GrootError(f"the screen capture is not valid: {exc.error_count()} error(s)") from None
    finally:
        path.unlink(missing_ok=True)


def _ask(
    settings: Settings, event: dict[str, object], *, as_json: bool = False
) -> tuple[str, list[dict[str, Any]]]:
    body = _request(settings, "POST", "/events", event)
    answer: str = body["answer"]
    proposals: list[dict[str, Any]] = body.get("proposals", [])
    if as_json:
        # One line, flushed before any speaking, so the helper can fill at once.
        print(json.dumps(body), flush=True)
        return answer, proposals
    print(answer)
    for proposal in proposals:
        print()
        _print_proposal(proposal)
    if proposals:
        print("\nNothing has run. `groot confirm <id>` runs it, `groot reject <id>` drops it.")
    return answer, proposals


def cmd_history(settings: Settings, args: argparse.Namespace) -> None:
    entries: list[dict[str, Any]] = _request(settings, "GET", f"/history?days={args.days}")
    if args.json:
        print(json.dumps(entries))
        return
    if not entries:
        print(f"Groot changed nothing in the last {args.days} day(s).")
    for entry in entries:
        at = datetime.fromisoformat(entry["at"]).astimezone(settings.tz)
        what = entry["what"] + (" (you confirmed)" if entry["confirmed"] else "")
        detail = f": {entry['detail']}" if entry["detail"] else ""
        print(f"{at:%a %d %b %H:%M}  {what}{detail}")


def cmd_new_conversation(settings: Settings, args: argparse.Namespace) -> None:
    _request(settings, "POST", "/conversation/reset")
    print("The next question starts fresh.")


def cmd_actions(settings: Settings, args: argparse.Namespace) -> None:
    proposals: list[dict[str, Any]] = _request(settings, "GET", "/actions")
    if args.json:
        print(json.dumps(proposals))
        return
    if not proposals:
        print("No pending actions.")
    for proposal in proposals:
        _print_proposal(proposal)
        print()


def cmd_confirm(settings: Settings, args: argparse.Namespace) -> None:
    proposals: list[dict[str, Any]] = _request(settings, "GET", "/actions")
    proposal = next((p for p in proposals if p["id"] == args.action_id), None)
    if proposal is None:
        raise GrootError(f"no pending action {args.action_id!r}; see `groot actions`")
    _print_proposal(proposal)
    if not args.yes and input("\nRun exactly this? [y/N] ").strip().lower() != "y":
        print("Not run. It stays pending until it expires.")
        return
    outcome = _request(settings, "POST", f"/actions/{args.action_id}/confirm")
    print(f"{outcome['status']}: {outcome['output']}")


def cmd_reject(settings: Settings, args: argparse.Namespace) -> None:
    outcome = _request(settings, "POST", f"/actions/{args.action_id}/reject")
    print(f"{outcome['status']}.")


def cmd_todos(settings: Settings, args: argparse.Namespace) -> None:
    todos: list[dict[str, Any]] = _request(settings, "GET", "/todos")
    if args.json:
        print(json.dumps(todos))
        return
    if not todos:
        print("Nothing on your list.")
    for todo in todos:
        due = (
            f"  (due {todo['due']}{', overdue' if todo['overdue'] else ''})" if todo["due"] else ""
        )
        print(f"[{todo['id']}] {todo['text']}{due}")


def cmd_todo_done(settings: Settings, args: argparse.Namespace) -> None:
    _request(settings, "POST", f"/todos/{args.todo_id}/done")
    print("Done.")


def cmd_run_job(settings: Settings, args: argparse.Namespace) -> None:
    body = _request(settings, "POST", f"/jobs/{args.job}/run")
    print(body["answer"])


# Measurement: these run in-process


def cmd_stats(settings: Settings, args: argparse.Namespace) -> None:
    from groot.storage.database import connect
    from groot.storage.request_log import RequestLog

    now = datetime.now(settings.tz)
    conn = connect(settings.db_path)
    try:
        since = now - timedelta(weeks=args.weeks - 1)  # this week and the ones before it
        weeks = RequestLog(conn).weekly_stats(since=since, until=now)
    finally:
        conn.close()
    print(
        f"{'week of':<12}{'yours':>6}{'voice':>7}{'follow-ups':>12}"
        f"{'tokens in/out':>18}{'p50 ms':>9}"
    )
    for w in weeks:
        tokens = f"{w.input_tokens}/{w.output_tokens}"
        print(
            f"{w.week_start:<12}{w.self_started:>6}{w.voice:>7}{w.followups:>12}"
            f"{tokens:>18}{w.median_latency_ms:>9}"
        )


def cmd_label_mail(settings: Settings, args: argparse.Namespace) -> None:
    from groot.core.mail_eval import load_labels, save_label

    path = settings.mail_labels_path
    done = {label.message_id for label in load_labels(path)} if path.exists() else set()
    scanned = asyncio.run(_scan_mail(settings, days=args.days))
    todo = [m for m in scanned if m["id"] not in done]
    if not todo:
        print("Nothing new to label.")
        return
    print(f"{len(todo)} messages. For each: s = should surface, i = ignore, q = stop.\n")
    labelled = 0
    for message in todo:
        print(f"{message['received']}  {message['from']}\n  {message['subject']}")
        print(f"  {message['snippet']}")
        answer = ""
        while answer not in {"s", "i", "q"}:
            answer = input("  [s/i/q] ").strip().lower()
        if answer == "q":
            break
        save_label(path, message["id"], surface=answer == "s")
        labelled += 1
        print()
    print(
        f"Labelled {labelled} ({labelled + len(done)} in {path}). "
        "Run `groot eval-mail` once you have 30."
    )


async def _scan_mail(settings: Settings, *, days: int) -> list[dict[str, Any]]:
    from groot.bootstrap import open_hub
    from groot.core.jobs.base import local_iso

    since = datetime.now(settings.tz) - timedelta(days=days)
    async with open_hub(settings) as hub:
        scan = await hub.read_json("rules__mail_scan", {"since": local_iso(since)})
    messages: list[dict[str, Any]] = scan.get("messages", [])
    return messages


def cmd_eval_mail(settings: Settings, _: argparse.Namespace) -> None:
    asyncio.run(_eval_mail(settings))


async def _eval_mail(settings: Settings) -> None:
    from groot.bootstrap import open_hub
    from groot.core.mail_eval import evaluate, load_labels
    from groot.llm.registry import build_provider
    from groot.memory.profile import load_profile

    labels = load_labels(settings.mail_labels_path)
    provider = build_provider(settings)
    async with open_hub(settings) as hub:
        report = await evaluate(hub, provider, labels, profile=load_profile(settings.profile_path))
    for decision, wanted in report.mismatches:
        item = decision.item
        said = "surface" if decision.surface else "ignore"
        want = "surface" if wanted else "ignore"
        print(f"x {item['from']}: {item['subject']}")
        print(f"  Groot: {said} ({decision.reason}); you: {want}")
    verdict = "PASS" if report.passed else "not yet"
    print(
        f"\nAgreed on {report.agreed} of {report.total} ({report.agreement:.0%}). "
        f"Target: 90% (27 of 30). {verdict}."
    )


def cmd_bakeoff(settings: Settings, args: argparse.Namespace) -> None:
    asyncio.run(_bakeoff(settings, args.questions, args.providers))


async def _bakeoff(settings: Settings, questions_path: Path, provider_names: str) -> None:
    from groot.bootstrap import open_hub
    from groot.core.bakeoff import load_questions, render_report, run_bakeoff
    from groot.llm.registry import build_provider

    try:
        questions = load_questions(questions_path)
    except FileNotFoundError:
        raise ConfigError(f"no questions file at {questions_path}") from None
    providers = [build_provider(settings, name.strip()) for name in provider_names.split(",")]
    async with open_hub(settings) as hub:
        answers = await run_bakeoff(settings, hub, providers, questions)
    out = settings.data_dir / f"bakeoff-{datetime.now(settings.tz):%Y%m%d-%H%M}.md"
    out.write_text(render_report(answers))
    print(f"Asked {len(questions)} questions of {len(providers)} models. Grade them in {out}")


# Plumbing


def _print_proposal(proposal: dict[str, Any]) -> None:
    print(f"Proposed action {proposal['id']}: {proposal['tool']} ({proposal['permission']})")
    for key, value in sorted(proposal["arguments"].items()):
        print(f"  {key}: {value}")


def _request(
    settings: Settings, method: str, path: str, payload: dict[str, object] | None = None
) -> Any:
    token = read_token(settings.api_token_path)
    try:
        response = httpx2.request(
            method,
            settings.base_url + path,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=180.0,
        )
    except httpx2.ConnectError:
        raise GrootError("the service is not running; start it with `groot serve`") from None
    is_json = response.headers.get("content-type", "").startswith("application/json")
    if response.is_error:
        detail = response.json().get("detail") if is_json else response.text
        raise GrootError(f"service error {response.status_code}: {detail}")
    return response.json() if is_json else None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="groot", description="Your personal assistant.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the data directory, API token, profile and rulebook")
    sub.add_parser("serve", help="run the local service")
    sub.add_parser("google-login", help="sign in to the assistant's Google account")
    sub.add_parser("rules-check", help="validate your mail rulebook and list its rules")
    sub.add_parser("notify-test", help="send a test message to your briefing channel")

    ask = sub.add_parser("ask", help="ask a question")
    ask.add_argument("question")
    ask.add_argument("--client", default="cli", help="who is asking, for the request log")
    ask.add_argument("--speak", action="store_true", help="also say the answer aloud (macOS)")
    ask.add_argument(
        "--screen", type=Path, help="a front-window capture from the helper (deleted after reading)"
    )
    ask.add_argument("--fill", action="store_true", help="the client can type into a field")
    ask.add_argument("--json", action="store_true", help="print the full result as one JSON line")
    ask.add_argument("--new", action="store_true", help="start fresh, not a follow-up")
    sub.add_parser("new-conversation", help="make the next question start fresh")
    history = sub.add_parser("history", help="what Groot changed: reminders, to-dos, memory, holds")
    history.add_argument("--days", type=int, default=7, help="how far back (up to retention)")
    history.add_argument("--json", action="store_true", help="machine-readable, for the helper")
    actions = sub.add_parser("actions", help="list writes waiting for your confirmation")
    actions.add_argument("--json", action="store_true", help="machine-readable, for the helper")
    sub.add_parser("client-settings", help="settings the macOS helper reads, as JSON")
    confirm = sub.add_parser("confirm", help="show a pending write in full, then run it")
    confirm.add_argument("action_id")
    confirm.add_argument("--yes", action="store_true", help="skip the y/N prompt")
    reject = sub.add_parser("reject", help="drop a pending write")
    reject.add_argument("action_id")
    todos = sub.add_parser("todos", help="list your open to-dos")
    todos.add_argument("--json", action="store_true", help="machine-readable, for the helper")
    todo_done = sub.add_parser("todo-done", help="mark a to-do done")
    todo_done.add_argument("todo_id")
    run_job = sub.add_parser("run-job", help="run a scheduled job now")
    run_job.add_argument("job", choices=JOBS)

    stats = sub.add_parser("stats", help="weekly usage: questions, voice, tokens, speed")
    stats.add_argument("--weeks", type=int, default=4, help="how many weeks to show")
    label = sub.add_parser("label-mail", help="label recent mail surface or ignore")
    label.add_argument("--days", type=int, default=7, choices=range(1, 15), metavar="1-14")
    sub.add_parser("eval-mail", help="score Groot's triage against your labels")
    bakeoff = sub.add_parser("bakeoff", help="ask the same questions of several models")
    bakeoff.add_argument("questions", type=Path, help="a text file, one question per line")
    bakeoff.add_argument("--providers", default="anthropic,openai")
    return parser


COMMANDS: dict[str, Callable[[Settings, argparse.Namespace], None]] = {
    "init": cmd_init,
    "serve": cmd_serve,
    "google-login": cmd_google_login,
    "rules-check": cmd_rules_check,
    "notify-test": cmd_notify_test,
    "ask": cmd_ask,
    "new-conversation": cmd_new_conversation,
    "history": cmd_history,
    "client-settings": cmd_client_settings,
    "actions": cmd_actions,
    "confirm": cmd_confirm,
    "reject": cmd_reject,
    "todos": cmd_todos,
    "todo-done": cmd_todo_done,
    "run-job": cmd_run_job,
    "stats": cmd_stats,
    "label-mail": cmd_label_mail,
    "eval-mail": cmd_eval_mail,
    "bakeoff": cmd_bakeoff,
}


def main() -> None:
    args = _parser().parse_args()
    try:
        settings = Settings()
    except ValidationError as exc:
        print(f"groot: invalid settings (see .env.example):\n{exc}", file=sys.stderr)
        sys.exit(2)
    try:
        COMMANDS[args.command](settings, args)
    except GrootError as exc:
        print(f"groot: {exc}", file=sys.stderr)
        sys.exit(1)
