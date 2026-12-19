# Taskshift

[![Tests](https://github.com/rinnegannn/taskshift/actions/workflows/tests.yml/badge.svg)](https://github.com/rinnegannn/taskshift/actions/workflows/tests.yml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Choose a model automatically for each Codex or Claude Code task. Taskshift reads the prompt locally, picks a tier, and starts your installed CLI. Routing takes **zero model calls** and needs only the Python standard library.

```console
$ taskshift "Fix spelling in README.md"
taskshift → codex / gpt-6-luna (fast, small editing or explanation task)

$ taskshift -p claude "Investigate intermittent checkout failures"
taskshift → claude / opus (deep, complex diagnosis)
```

## Get started

Use Python 3.10+ and sign in to [Codex CLI](https://developers.openai.com/codex/cli/) or [Claude Code](https://code.claude.com/docs/en/quickstart). With Git and pipx installed, run

```sh
pipx install git+https://github.com/rinnegannn/taskshift.git
taskshift --doctor
taskshift --dry-run "Implement pagination"
```

You can also [download taskshift.py](https://raw.githubusercontent.com/rinnegannn/taskshift/main/taskshift.py) and run `python3 taskshift.py --help` directly. On Windows use `py taskshift.py --help`.

From a trusted Git repository, try a real task with the provider you use.

```sh
taskshift -p codex --read-only --report "Summarize the README in three bullets"
taskshift -p claude --budget 0.50 --report "Summarize the README in three bullets"
```

Taskshift prefers Codex when both are on PATH. Pin a provider with `-p` or `TASKSHIFT_PROVIDER` to control where prompts go. Taskshift never retries with another provider. `--doctor` shows paths and configured models. It cannot verify your account access.

## How routing works

| Tier | Codex | Reasoning | Claude Code | Example |
| --- | --- | --- | --- | --- |
| fast | gpt-6-luna | low | haiku | Rename a local variable |
| balanced | gpt-6.2-sol | medium | sonnet | Add a CSV export |
| deep | gpt-6.3-astra | high | opus | Diagnose a race condition |

The English rules consider sensitive operations, complexity, task count, length and simple edits. Unclear tasks usually get balanced. Only the prompt is scored. The router cannot see the size of your codebase or verify the result. Short prompts in other languages may need a manual tier.

- **balanced** is the default policy.
- **economy** sends more short prompts to fast.
- **quality** promotes more implementation work and long prompts to deep.

```sh
taskshift --policy economy "List the project folders"
taskshift --policy quality "Build an import endpoint"
taskshift --tier deep "Review my diff"
taskshift --chat "Help me debug this flaky test"
taskshift --report < task.txt
```

Each invocation selects once. Interactive chat keeps the initial model for follow-ups unless you switch it in the CLI. Start a new task to route again. Existing `codex` and `claude` commands stay unchanged.

## Use your own models

Model access and pricing vary by account. Set any combination of `TASKSHIFT_<PROVIDER>_<TIER>` variables in your shell profile. Use model IDs supported by your CLI and, for Codex, the reasoning level in the table.

```sh
export TASKSHIFT_PROVIDER=claude
export TASKSHIFT_POLICY=economy
export TASKSHIFT_CLAUDE_BALANCED=sonnet
export TASKSHIFT_CODEX_FAST=gpt-6-luna
```

## Cost and privacy

- Preview a route with `-n` or `--dry-run`. The JSON omits prompt text and works offline.
- Normal runs inherit the CLI's credentials, tools, permissions and logging. A task may change files. Use `--read-only` to request Codex's read-only sandbox. Only run trusted prompts.
- One-shot prompts reach the child process via stdin. Use a pipe to keep prompt text out of shell history and command arguments. Interactive mode passes the initial prompt as an argument.
- `--report` buffers CLI output until completion, prints answer text on stdout and usage on stderr. Claude can also report estimated USD. Taskshift stores no prompt history.
- [Claude's budget flag](https://code.claude.com/docs/en/cli-reference) checks estimated spend and can overshoot. Taskshift rejects budgets for Codex or interactive sessions.
- A cheaper model can require more retries. CLI context, tool output and cache hits affect actual cost. Compare usage and correctness on representative tasks before choosing a policy. No savings percentage is guaranteed.

## Contribute

Run `python3 -m unittest discover -s tests -v`. The suite uses stand-in CLIs and requires no account or token spend. For routing changes, include a sanitized prompt and a regression test for the intended tier. Please leave credentials and private repository details out of issues.

[MIT license](LICENSE)
