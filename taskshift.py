#!/usr/bin/env python3
"""Select a model locally and launch one coding task."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from decimal import Decimal, InvalidOperation

MODELS = {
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
    if provider == "codex":
        cmd = ["codex"] if args.chat else ["codex", "exec"]
        cmd += ["--model", model, "-c", f'model_reasoning_effort="{EFFORT[tier]}"']
        if args.report:
            cmd.append("--json")
        if args.read_only:
            cmd += ["--sandbox", "read-only"]
        if not args.chat:
            cmd.append("-")
    else:
        cmd = ["claude", "--model", model]
        if not args.chat:
            cmd.append("-p")
        if args.report:
            cmd += ["--output-format", "json"]
        if args.budget:
            cmd += ["--max-budget-usd", args.budget]
    return cmd


def report(cmd, prompt):
    # Avoid writing task content or provider responses to a local telemetry file.
    result = subprocess.run(cmd, input=prompt,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        if cmd[0] == "claude":
            data = json.loads(result.stdout)
            print(data.get("result", ""))
            print(json.dumps({"usage": data.get("usage"),
                              "total_cost_usd": data.get("total_cost_usd")}), file=sys.stderr)
            return result.returncode or int(bool(data.get("is_error")))
        found = False
        failed = False
        for line in result.stdout.splitlines():
            event = json.loads(line)
            item = event.get("item", {})
            if event["type"] == "item.completed" and item.get("type") == "agent_message":
                print(item["text"])
            elif event["type"] == "turn.completed":
                found = True
                print(json.dumps({"usage": event.get("usage")}), file=sys.stderr)
            elif event["type"] in ("error", "turn.failed"):
                print(line, file=sys.stderr)
                failed |= event["type"] == "turn.failed"
        return result.returncode or int(failed or not found)
    except (ValueError, AttributeError, TypeError, KeyError):
        print("Unexpected provider output. Raw response follows.", file=sys.stderr)
        print(result.stdout, end="")
        return result.returncode or 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="?", help="quoted task, or pipe via stdin")
    parser.add_argument("-p", "--provider", choices=MODELS, default=os.getenv("TASKSHIFT_PROVIDER"))
    parser.add_argument("--policy", choices=("economy", "balanced", "quality"),
                        default=os.getenv("TASKSHIFT_POLICY", "balanced"))
    parser.add_argument("--tier", choices=EFFORT, help="override the automatic tier")
    parser.add_argument("-n", "--dry-run", action="store_true", help="preview as JSON without calling a CLI")
    parser.add_argument("--chat", action="store_true", help="start an interactive session")
    parser.add_argument("--report", action="store_true", help="show usage after a one-shot run")
    parser.add_argument("--budget", metavar="USD", help="Claude print mode estimated spending limit")
    parser.add_argument("--read-only", action="store_true", help="request the Codex read-only sandbox")
    parser.add_argument("--doctor", action="store_true", help="inspect CLI paths and model mappings")
    parser.add_argument("--version", action="version", version="taskshift 0.1.0")
    args = parser.parse_args(argv)
    paths = {name: shutil.which(name) for name in MODELS}
    provider = args.provider or ("claude" if paths["claude"] and not paths["codex"] else "codex")
    if provider not in MODELS or args.policy not in ("economy", "balanced", "quality"):
        parser.error("invalid TASKSHIFT_PROVIDER or TASKSHIFT_POLICY")
    if args.doctor:
        for name, path in paths.items():
            print(name, path or "missing", {t: model_for(name, t) for t in EFFORT})
        print("Selected", provider, args.policy)
        return int(not paths[provider])
    if args.chat and (args.report or args.prompt is None or not sys.stdin.isatty()):
        parser.error("--chat requires a terminal and a prompt argument, without --report")
    if args.read_only and provider != "codex":
        parser.error("--read-only requires Codex")
    if args.budget is not None:
        try:
            amount = Decimal(args.budget)
            if provider != "claude" or args.chat or not amount.is_finite() or amount <= 0:
                raise ValueError
        except (InvalidOperation, ValueError):
            parser.error("--budget requires a positive USD amount and Claude print mode")
    prompt = args.prompt
    if prompt is None and not sys.stdin.isatty():
        prompt = sys.stdin.read()
    if not prompt or not prompt.strip():
        parser.error("provide a quoted task or pipe a prompt to stdin")
    tier, reason = (args.tier, "manual override") if args.tier else classify(prompt, args.policy)
    model = model_for(provider, tier)
    cmd = command(provider, model, tier, args)
    if args.dry_run:
        print(json.dumps(dict(provider=provider, tier=tier, model=model, reason=reason,
                              policy=args.policy, command=cmd)))
        return 0
    if not paths[provider]:
        parser.error(f"{provider} missing from PATH. Install and sign in to that CLI first.")
    print(f"taskshift → {provider} / {model} ({tier}, {reason})", file=sys.stderr)
    if args.chat:
        os.execvp(provider, cmd + ["--", prompt])
    if args.report:
        return report(cmd, prompt)
    return subprocess.run(cmd, input=prompt.encode()).returncode


def cli():
    try:
        code = main()
        sys.exit(code if code >= 0 else 128 - code)
    except (ValueError, OSError) as exc:
        sys.exit(f"taskshift: {exc}")
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    cli()
