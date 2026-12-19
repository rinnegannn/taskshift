#!/usr/bin/env python3
"""Select a model locally and launch one coding task."""

import argparse
import datetime as dt
import math
from pathlib import Path
import shlex
import sqlite3
from contextlib import closing, nullcontext
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, InvalidOperation

MODELS = {
    "ollama": dict.fromkeys(("fast", "balanced", "deep"), "qwen2.5-coder:7b"),
    "codex": {"fast": "gpt-6-luna", "balanced": "gpt-6.2-sol", "deep": "gpt-6.3-astra"},
    "claude": {"fast": "haiku", "balanced": "sonnet", "deep": "opus"},
}
EFFORT = {"fast": "low", "balanced": "medium", "deep": "high"}

# Ordered by consequence. A small wording change can still touch a sensitive system.
RULES = [
    ("sensitive operation", r"security|auth(?:entication|orization)?|oauth|permissions?|"
     r"credentials?|secrets?|payments?|billing|privacy|encryption|production|data loss|"
     r"delete all|drop table|rollback"),
    ("complex diagnosis", r"race conditions?|deadlocks?|concurren\w*|intermittent|"
     r"flaky|memory leaks?|root cause|regressions?|distributed|corruption|bottlenecks?"),
    ("system design", r"architect\w*|redesign|migrat\w*|multi[- ](?:service|repo)|"
     r"across (?:all|multiple|the entire)|from scratch|end[- ]to[- ]end|"
     r"design (?:a |an |the )?(?:system|database|api|schema)"),
]
WORK = (r"implement|build|debug|investigate|refactor|integrate|optimi[sz]e|review|"
        r"deploy|rewrite|diagnose|analy[sz]e|benchmark|tests?|feature|bug|crash|"
        r"add|create|fix|update|change|remove|replace|write|design")
SIMPLE = (r"typos?|spelling|grammar|punctuation|docstrings?|commit message|"
          r"format(?:ting)?|reformat|alphabetize|indentation|whitespace|"
          r"rename (?:a |the |this )?(?:local |single )?(?:variable|parameter|file)|"
          r"summarize|translate|explain (?:this|the following) (?:line|regex|snippet|command)")


def matches(pattern, value):
    return re.search(r"\b(?:" + pattern + r")\b", value)


def classify(prompt, policy="balanced"):
    value = " ".join(prompt.casefold().split())
    actions = re.findall(r"\b(?:" + WORK + r")\b", value)
    factual = re.match(r"^(?:what (?:is|are) (?:a |an |the )?|define |name one |"
                       r"what does .{1,60} stand for)", value)
    if (factual and len(prompt) <= 150 and not actions
            and not matches(RULES[0][1], value)
            and not matches(r"and|why|how|best|our|my|should|tradeoffs?|vs", value)):
        return "fast", "short factual question"
    for reason, pattern in RULES:
        if matches(pattern, value):
            return "deep", reason
    if len(actions) >= 4:
        return "deep", "multiple work items"
    if len(prompt) <= 600 and matches(SIMPLE, value) and (
        not actions or (len(actions) == 1 and actions[0] in
                        {"fix", "add", "update", "change", "write", "remove", "replace"})
    ):
        return "fast", "small editing or explanation task"
    if policy == "economy" and len(prompt) <= 240 and not actions:
        return "fast", "short task under economy policy"
    if policy == "quality" and (actions or len(prompt) > 600):
        return "deep", "substantial task under quality policy"
    return "balanced", "general task or uncertain scope"


def model_for(provider, tier):
    key = f"TASKSHIFT_{provider}_{tier}".upper()
    model = os.getenv(key, MODELS[provider][tier])
    if not model or model.startswith("-") or any(c.isspace() for c in model):
        raise ValueError(f"invalid model in {key}")
    return model


def command(provider, model, tier, args):
    if provider == "ollama":
        return ["ollama", "run", model]
    if provider == "codex":
        cmd = ["codex"] if args.chat else ["codex", "exec"]
        cmd += ["--model", model, "-c", f'model_reasoning_effort="{EFFORT[tier]}"']
        if args.track:
            cmd.append("--json")
        if args.standalone:
            cmd += ["--skip-git-repo-check", "--ephemeral"]
        if args.read_only or args.standalone:
            cmd += ["--sandbox", "read-only"]
        if not args.chat:
            cmd.append("-")
    else:
        cmd = ["claude", "--model", model]
        if not args.chat:
            cmd.append("-p")
        if args.track:
            cmd += ["--output-format", "json"]
        if args.budget:
            cmd += ["--max-budget-usd", args.budget]
    return cmd


TIERS = list(EFFORT)
HOME = Path(os.getenv("TASKSHIFT_HOME", Path.home() / ".config" / "taskshift"))
CONFIG = HOME / "config.json"


def load_config():
    if not CONFIG.exists():
        return {}
    settings = json.loads(CONFIG.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("config.json must contain an object")
    return settings


def setup(paths):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    if CONFIG.exists():
        raise ValueError(f"Settings already exist. Edit {CONFIG}")
    default = next((p for p in ("codex", "claude", "ollama") if paths[p]), "codex")
    provider = input(f"Provider (codex/claude/ollama) [{default}] ").strip() or default
    policy = input("Policy (economy/balanced/quality) [balanced] ").strip() or "balanced"
    if provider not in MODELS or policy not in POLICIES:
        raise ValueError("Unknown provider or policy")
    track = input("Track local usage counts? [Y/n] ").lower() not in ("n", "no")
    with CONFIG.open("x", encoding="utf-8") as file:
        json.dump(dict(provider=provider, policy=policy, track=track, rates={}), file, indent=2)
    print(f"Saved {CONFIG}")
    return 0


def discover(paths):
    cache = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "models_cache.json"
    if cache.exists():
        models = json.loads(cache.read_text())["models"]
        print("Codex cached models:", ", ".join(m["slug"] for m in models
                                                if m.get("visibility") == "list"))
    if paths["claude"]:
        print("Claude aliases:", ", ".join(MODELS["claude"].values()))
    if paths["ollama"]:
        subprocess.run(["ollama", "list"], check=True)
    return 0


def ledger():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(HOME / "usage.sqlite3")
    db.execute("""CREATE TABLE IF NOT EXISTS attempts (
        day TEXT, provider TEXT, model TEXT, tier TEXT, category TEXT,
        input INTEGER, cached INTEGER, output INTEGER, usd REAL, status TEXT)""")
    return db


def today():
    return dt.date.today().isoformat()


def summary(db, since=""):
    rows = db.execute("""SELECT provider, model, tier, count(*), sum(input), sum(cached),
        sum(output), sum(usd), count(*)-count(usd), count(*)-count(input),
        sum(status='passed'), sum(status='failed')
        FROM attempts WHERE day>=? GROUP BY provider, model, tier ORDER BY 1,2,3""", (since,))
    fields = "provider model tier calls input cached output usd unpriced unmetered passed failed"
    return [dict(zip(fields.split(), row)) for row in rows]


def dashboard(period, as_json):
    since = {"today": today(), "month": today()[:7], "all": ""}[period]
    with closing(ledger()) as db:
        rows = summary(db, since)
    if as_json:
        print(json.dumps(rows))
        return 0
    print(f"Taskshift · {period} · {sum(r['calls'] for r in rows)} attempts")
    print(f"{'Provider / model':34} {'Tier':9} Calls    Input   Cached   Output   Known USD  Checks P/F")
    for row in rows:
        label = f"{row['provider']} / {row['model']}"
        cost = "?" if row["usd"] is None else f"{row['usd']:.5f}"
        counts = " ".join(f"{str(row[k] if row[k] is not None else '?'):>8}"
                          for k in ("input", "cached", "output"))
        print(f"{label:34} {row['tier']:9} {row['calls']:5}{counts} {cost:>11}  "
              f"{row['passed']}/{row['failed']}")
    priced = [r['usd'] for r in rows if r['usd'] is not None]
    total = f"{sum(priced):.5f}" if priced else "unknown"
    print(f"Known USD {total} · "
          f"{sum(r['unpriced'] for r in rows)} unpriced · "
          f"{sum(r['unmetered'] for r in rows)} missing token counts")
    return 0


def enforce_targets(db, args, provider, model):
    for period, since in (("daily", today()), ("monthly", today()[:7])):
        for unit, field in (("usd", "usd"), ("tokens", "input+output")):
            target = getattr(args, f"{period}_{unit}")
            if target is None:
                continue
            if provider == "ollama" or (unit == "usd" and provider == "codex"
                                        and model not in args.rates):
                raise ValueError(f"Cannot enforce {unit} target on {model}. Check metering and rates.")
            used, missing = db.execute(f"""SELECT sum({field}), count(*)-count({field})
                FROM attempts WHERE day>=?""", (since,)).fetchone()
            if missing or (used or 0) >= target:
                reason = "missing usage or prices" if missing else "target reached"
                raise ValueError(f"{period} {unit} guard stopped this call ({reason})")


def measure(provider, model, usage, cost, rates):
    if cost is not None and (not isinstance(cost, (float, int)) or not math.isfinite(cost) or cost < 0):
        cost = None
    if not isinstance(usage, dict):
        return None, None, None, cost
    raw = usage.get("input_tokens")
    output = usage.get("output_tokens")
    cached = usage.get("cached_input_tokens", usage.get("cache_read_input_tokens", 0))
    writes = usage.get("cache_creation_input_tokens", 0)
    if not all(isinstance(n, int) and n >= 0 for n in (raw, output, cached, writes)):
        return None, None, None, cost
    total = raw + cached + writes if provider == "claude" else raw
    if cached > total:
        return None, None, None, cost
    if provider == "codex" and model in rates:
        fresh, read, out = rates[model]
        cost = ((total - cached) * fresh + cached * read + output * out) / 1_000_000
    return total, cached, output, cost


def execute(cmd, prompt, cwd=None):
    result = subprocess.run(cmd, input=prompt, cwd=cwd, stdout=subprocess.PIPE,
                            text=True, encoding="utf-8")
    code = result.returncode
    if cmd[0] == "ollama":
        return code, result.stdout, None, None
    try:
        if cmd[0] == "claude":
            data = json.loads(result.stdout)
            return (code or int(bool(data.get("is_error"))), data["result"],
                    data.get("usage"), data.get("total_cost_usd"))
        answers, usage, done = [], None, False
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            item = event.get("item", {})
            if event["type"] == "item.completed" and item.get("type") == "agent_message":
                answers.append(item["text"])
            elif event["type"] == "turn.completed":
                done = True
                usage = event.get("usage")
            elif event["type"] in ("error", "turn.failed"):
                print(line, file=sys.stderr)
                if event["type"] == "turn.failed":
                    code = code or 1
        return code or int(not done), "\n".join(answers), usage, None
    except (ValueError, AttributeError, TypeError, KeyError):
        print("Unexpected provider output. Raw response follows.", file=sys.stderr)
        return code or 1, result.stdout, None, None


def repo_scope(prompt):
    if not shutil.which("git"):
        return False
    result = subprocess.run(["git", "ls-files", "-z"], capture_output=True)
    files = [os.fsdecode(name) for name in result.stdout.split(b"\0") if name]
    mentioned = [f for f in files if f in prompt and len(f) > 3]
    return len(mentioned) >= 3 or (len(mentioned) >= 2 and
                                  len({Path(f).parent for f in mentioned}) > 1)


def route(prompt, args, db):
    tier, category = classify(prompt, args.policy)
    if args.tier:
        tier, category = args.tier, "manual override"
    elif args.repo and repo_scope(prompt):
        tier, category = "deep", "multiple tracked files"
    reason = category
    if args.learn and not args.tier and tier != "deep" and db is not None:
        provider = args.routes.get(tier, args.provider)
        history = db.execute("""SELECT status FROM attempts WHERE provider=? AND model=?
            AND tier=? AND category=? AND status IN ('passed','failed')
            ORDER BY rowid DESC LIMIT 5""", (provider, model_for(provider, tier), tier, category))
        outcomes = [row[0] for row in history]
        if outcomes.count("failed") >= 3:
            tier = TIERS[TIERS.index(tier) + 1]
            reason = "recent check failures"
    return tier, reason, category


def with_context(prompt, history, limit):
    # Only carry complete exchanges. Never truncate the user's current instructions.
    parts = []
    for question, answer in reversed(history):
        part = f"User: {question}\nAssistant: {answer}\n"
        if len(part) > limit:
            break
        parts.append(part)
        limit -= len(part)
    if not parts:
        return prompt
    return "Previous conversation:\n" + "".join(reversed(parts)) + "\nCurrent request:\n" + prompt


def run_task(prompt, args, history, db):
    if args.compact:
        prompt = re.sub(r"\n{3,}", "\n\n", prompt)
    tier, reason, category = route(prompt, args, db)
    provider = args.routes.get(tier, args.provider)
    if history and args.last_provider != provider:
        history.clear()
    args.last_provider = provider
    combined = with_context(prompt, history, args.context)
    for attempt in range(2):
        model = model_for(provider, tier)
        cmd = command(provider, model, tier, args)
        if args.dry_run:
            print(json.dumps(dict(provider=provider, tier=tier, model=model, reason=reason,
                                  policy=args.policy, command=cmd, prompt_chars=len(combined))))
            return 0
        if not shutil.which(provider):
            print(f"{provider} missing from PATH. Install it first.", file=sys.stderr)
            return 2
        if args.record:
            enforce_targets(db, args, provider, model)
        print(f"taskshift → {provider} / {model} ({tier}, {reason})", file=sys.stderr)
        if args.chat:
            os.execvp(provider, cmd + ["--", prompt])
        if not args.track:
            return subprocess.run(cmd, input=combined.encode()).returncode
        with tempfile.TemporaryDirectory() if args.standalone else nullcontext() as cwd:
            code, answer, usage, usd = execute(cmd, combined, cwd)
        if answer:
            print(answer, flush=True)
        reading = measure(provider, model, usage, usd, args.rates)
        if args.report:
            print(json.dumps({"usage": usage, "total_cost_usd": reading[-1]}), file=sys.stderr)
        status = "error" if code else "completed"
        if args.record:
            with db:
                row = db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (today(), provider, model, tier, category, *reading, status)).lastrowid
        if code:
            return code
        if args.check:
            check = subprocess.run(args.check, stdin=subprocess.DEVNULL, stdout=sys.stderr)
            status = "failed" if check.returncode else "passed"
            with db:
                db.execute("UPDATE attempts SET status=? WHERE rowid=?", (status, row))
            if check.returncode:
                if (not args.escalate or attempt or tier == "deep"
                        or check.returncode < 0 or check.returncode in (126, 127, 130)):
                    return check.returncode
                tier = TIERS[TIERS.index(tier) + 1]
                reason = "verification failed"
                combined += ("\nA previous attempt left changes in this workspace. "
                             "The local verification command failed. Inspect the existing changes, "
                             "correct the remaining problem, and avoid repeating completed actions.")
                continue
        if args.context and len(prompt) + len(answer) <= args.context:
            history.append((prompt, answer))
            del history[:-10]
        else:
            history.clear()
        return 0


POLICIES = ("economy", "balanced", "quality")


def session(args, db):
    history = []
    print("Taskshift · /stats /clear /policy economy|balanced|quality /exit", file=sys.stderr)
    while True:
        try:
            prompt = input("taskshift> ")
        except EOFError:
            return 0
        if not prompt.strip():
            continue
        if prompt in ("/quit", "/exit"):
            return 0
        if prompt == "/clear":
            history.clear()
        elif prompt == "/stats":
            dashboard("today", False)
        elif prompt.startswith("/policy "):
            if prompt[8:] in POLICIES:
                args.policy = prompt[8:]
            else:
                print("Choose economy, balanced or quality.", file=sys.stderr)
        else:
            try:
                status = run_task(prompt, args, history, db)
                if status:
                    print(f"Task exited with status {status}", file=sys.stderr)
            except (ValueError, OSError) as exc:
                print(f"taskshift: {exc}", file=sys.stderr)


def main(argv=None):
    settings = load_config()
    parser = argparse.ArgumentParser(description=__doc__)
    add = parser.add_argument
    add("prompt", nargs="?", help="quoted task, pipe stdin, or omit for a routed session")
    add("-p", "--provider", choices=MODELS, default=os.getenv("TASKSHIFT_PROVIDER", settings.get("provider")))
    add("--policy", choices=POLICIES, default=os.getenv("TASKSHIFT_POLICY", settings.get("policy", "balanced")))
    add("--tier", choices=EFFORT, help="override the automatic tier")
    add("-n", "--dry-run", action="store_true", help="preview JSON without calling a CLI")
    add("--chat", action="store_true", help="start native provider chat, fixed initial model")
    add("--report", action="store_true", help="show usage and record unless --no-track")
    add("--track", action=argparse.BooleanOptionalAction, default=settings.get("track"), help="record local usage")
    add("--watch", action="store_true", help="refresh the usage dashboard every two seconds")
    add("--stats", nargs="?", const="all", choices=("today", "month", "all"))
    add("--json", action="store_true", help="machine-readable stats")
    add("--budget", metavar="USD", help="Claude estimated spending limit per call")
    for period in ("daily", "monthly"):
        for unit in ("tokens", "usd"):
            key = f"{period}_{unit}"
            add(f"--{period}-{unit}", type=float, default=settings.get(key),
                help=f"stop new attempts after {period} {unit} target")
    add("--read-only", action="store_true", help="request Codex read-only sandbox")
    add("--doctor", action="store_true", help="inspect CLI paths and model mappings")
    add("--models", action="store_true", help="discover cached Codex and installed Ollama models")
    add("--setup", action="store_true", help="create user settings")
    add("--context", type=int, default=settings.get("context", 4000), help="session history character limit")
    add("--standalone", action="store_true", help="run Codex outside the repository, read-only")
    add("--compact", action="store_true", help="collapse repeated blank lines in prose")
    add("--repo", action="store_true", default=settings.get("repo", False), help="consider tracked filenames")
    add("--check", help="local verification command, executed without a shell")
    add("--escalate", action="store_true", help="retry once on a failed check")
    add("--learn", action="store_true", default=settings.get("learn", False), help="adapt using recent checks")
    add("--split", action="store_true", help="split prose at explicit then transitions")
    add("--steps", action="store_true", help="route each nonempty prompt line separately")
    add("--auto", action="store_true", help="use configured per-tier provider routes")
    add("--version", action="version", version="taskshift 0.2.0")
    args = parser.parse_args(argv)
    paths = {name: shutil.which(name) for name in MODELS}
    args.provider = args.provider or ("claude" if paths["claude"] and not paths["codex"] else "codex")
    if args.provider not in MODELS or args.policy not in POLICIES:
        parser.error("invalid provider or policy")
    if args.setup:
        return setup(paths)
    if args.models:
        return discover(paths)
    if args.watch and (not sys.stdout.isatty() or args.json):
        parser.error("--watch requires an interactive terminal without --json")
    if args.stats or args.watch:
        while args.watch:
            print("\033[2J\033[H", end="")
            dashboard(args.stats or "today", False)
            time.sleep(2)
        return dashboard(args.stats, args.json)
    if args.doctor:
        for name, path in paths.items():
            print(name, path or "missing", {t: model_for(name, t) for t in EFFORT})
        print("Selected", args.provider, args.policy, "Settings", CONFIG)
        return int(not paths[args.provider])
    args.routes = settings.get("routes", {}) if args.auto else {}
    if args.auto and (not isinstance(args.routes, dict) or not args.routes or
                      any(t not in TIERS or p not in MODELS for t, p in args.routes.items())):
        parser.error("--auto needs a routes object mapping tiers to providers in config.json")
    args.rates = settings.get("rates", {})
    if not isinstance(args.rates, dict) or any(
        not isinstance(rate, list) or len(rate) != 3 or
        not all(isinstance(n, (int, float)) and math.isfinite(n) and n >= 0 for n in rate)
        for rate in args.rates.values()
    ):
        parser.error("rates must map models to three nonnegative USD prices per million tokens")
    limits = [args.daily_tokens, args.monthly_tokens, args.daily_usd, args.monthly_usd]
    if any(x is not None and (not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0)
           for x in limits) or not isinstance(args.context, int) or args.context < 0:
        parser.error("targets must be positive and context must be nonnegative")
    if args.chat and (args.report or args.check or args.steps or args.split or any(limits)
                      or args.prompt is None or not sys.stdin.isatty() or args.provider == "ollama"
                      or args.auto):
        parser.error("--chat needs a terminal and a prompt without tracking, routes, checks or limits")
    if args.standalone and (args.provider != "codex" or args.auto or args.chat or args.check or args.repo):
        parser.error("--standalone requires Codex without repo context, chat, checks or routes")
    if args.read_only and (args.provider != "codex" or args.auto or args.check):
        parser.error("--read-only requires Codex without routes or external checks")
    if args.budget is not None:
        try:
            amount = Decimal(args.budget)
            if (args.provider != "claude" or args.chat or args.auto
                    or not amount.is_finite() or amount <= 0):
                raise ValueError
        except (InvalidOperation, ValueError):
            parser.error("--budget requires a positive USD amount and Claude print mode")
    if args.track is False and (args.check is not None or any(limits)):
        parser.error("checks and targets require tracking. Enable --track.")
    if args.check is not None:
        args.check = shlex.split(args.check)
        if not args.check:
            parser.error("--check requires a command")
    if args.escalate and (not args.check or args.tier or args.budget or args.auto
                          or args.provider == "ollama"):
        parser.error("--escalate needs --check and automatic tiers on one coding CLI without --budget")
    prompt = args.prompt
    if prompt is None and not sys.stdin.isatty():
        prompt = sys.stdin.read()
    if (prompt is not None and not prompt.strip()) or (prompt is None and (args.steps or args.split)):
        parser.error("provide a quoted task or pipe a prompt to stdin")
    args.record = not args.chat and (args.track is True or (args.report and args.track is not False) or args.check is not None
                                     or (prompt is None and args.track is None) or any(limits))
    args.track = args.record or args.report or (not args.chat and prompt is None) or args.standalone
    args.last_provider = None
    need_db = (args.record and not args.dry_run) or args.learn
    with closing(ledger()) if need_db else nullcontext() as db:
        if db and not args.dry_run:
            with db:
                for model, (fresh, cached, output) in args.rates.items():
                    db.execute("""UPDATE attempts SET usd =
                        ((input-cached)*? + cached*? + output*?) / 1000000.0
                        WHERE provider='codex' AND model=? AND usd IS NULL AND input IS NOT NULL""",
                               (fresh, cached, output, model))
        if prompt is None:
            return session(args, db)
        tasks = prompt.splitlines() if args.steps else [prompt]
        if args.split:
            tasks = [part for task in tasks for part in
                     re.split(r"(?:,|;|\.| and)\s+then\s+", task, flags=re.I)]
        for task in tasks:
            if not task.strip():
                continue
            status = run_task(task, args, [], db)
            if status:
                return status
    return 0


def cli():
    try:
        code = main()
        sys.exit(code if code >= 0 else 128 - code)
    except (ValueError, OSError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        sys.exit(f"taskshift: {exc}")
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    cli()
