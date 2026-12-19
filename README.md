# Taskshift

[![Tests](https://github.com/rinnegannn/taskshift/actions/workflows/tests.yml/badge.svg)](https://github.com/rinnegannn/taskshift/actions/workflows/tests.yml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Route each coding request to a model using local rules. Start a conversation, run a single task, or verify work with your test suite and retry once on a stronger model. Routing uses **zero extra model calls**.

```console
$ taskshift
taskshift> Fix a typo in README.md
taskshift → codex / gpt-6-luna (fast, small editing or explanation task)
taskshift> Implement pagination
taskshift → codex / gpt-6.2-sol (balanced, general task or uncertain scope)
taskshift> Investigate intermittent timeouts
taskshift → codex / gpt-6.3-astra (deep, complex diagnosis)
```

## Install

Use Python 3.10+ and sign in to [Codex](https://developers.openai.com/codex/cli/) or [Claude Code](https://code.claude.com/docs/en/quickstart). For local text generation, install Ollama and a model. Choose one installation method.

```sh
pipx install git+https://github.com/rinnegannn/taskshift.git
```

Or download [taskshift.py](https://github.com/rinnegannn/taskshift/releases/latest/download/taskshift.py) and use `python3 taskshift.py` directly. The script has no third-party Python dependencies.

<details>
<summary>npm, Homebrew, VS Code and shell shortcuts</summary>

Install from GitHub via npm with Python and Git available.

```sh
npm install -g github:rinnegannn/taskshift
```

For Homebrew, use the repository as a custom tap.

```sh
brew tap rinnegannn/taskshift https://github.com/rinnegannn/taskshift.git
brew install rinnegannn/taskshift/taskshift
```

For VS Code, install the CLI on PATH, then download the VSIX from [Releases](https://github.com/rinnegannn/taskshift/releases/latest). Choose **Extensions → Install from VSIX**. Open a trusted folder and select **Taskshift: Start Routed Session** or **Taskshift: Show Usage** in the Command Palette.

From a clone, run `source shell/taskshift.sh` in Bash or Zsh for `taskshift_preview`, `taskshift_save` and `taskshift_usage`. Existing provider commands stay unchanged.

</details>

## First run

```sh
taskshift --doctor
taskshift --models
taskshift --setup
taskshift -n "Implement pagination"
taskshift
```

Setup is optional. It creates `~/.config/taskshift/config.json` once. Without settings Taskshift prefers Codex, then Claude. Pin a provider with `-p codex`, `-p claude` or `-p ollama`. Discovery lists cached Codex models, Claude aliases and local Ollama models. Verify access with your provider.

Run from a trusted project. Providers may edit files or use tools. Use `--read-only` for the Codex read-only sandbox. A dry run (`-n`) previews the routing decision without running a model or printing the prompt.

### Start with /ts

In Bash, add this line to `~/.bashrc` or source `shell/taskshift.sh` from a clone.

```bash
/ts() { command taskshift "$@"; }
```

Open a new terminal in your project and type `/ts` once. Enter plain prompts at `taskshift>`. Use `/exit` to return to the shell. For a free routing preview session, start with `/ts -n`.

This shortcut runs in your shell. It cannot change routing inside an existing Codex or Claude chat.

### Sessions and context

Each line in a Taskshift session starts a new CLI call. The current request determines the tier. Up to ten previous complete exchanges fit within a default 4,000-character history allowance. History lives in memory, clears on provider changes, and excludes tool transcripts. Large exchanges can fall out of context. Files in the workspace persist.

- Use `/clear`, `/stats`, `/policy economy`, `/policy quality`, `/policy balanced` and `/exit`.
- Use `taskshift --context 0` to keep requests independent.
- Use `taskshift --standalone "What is a queue?"` for a read-only, ephemeral Codex call from an empty temporary directory. CLI instructions and system overhead can still be substantial.
- Use `--compact` for prose to collapse repeated blank lines. Avoid this for whitespace-sensitive content.
- Use `taskshift --chat "Review my branch"` to open native Codex or Claude chat. Native chat selects once and bypasses Taskshift usage tracking.

### Routing

| Tier | Codex | Reasoning | Claude Code | Example |
| --- | --- | --- | --- | --- |
| fast | gpt-6-luna | low | haiku | Fix spelling |
| balanced | gpt-6.2-sol | medium | sonnet | Add CSV export |
| deep | gpt-6.3-astra | high | opus | Diagnose a race condition |

English rules consider sensitive operations, complexity, task count, length and simple edits. `--policy economy` favors fast for short prompts. `--policy quality` promotes implementation work. `--tier deep` pins a tier. `--repo` checks Git-tracked filenames mentioned in the prompt and promotes work touching three files or two directories. It does not analyze dependencies.

```sh
taskshift --repo -n "Update taskshift.py and tests/test_taskshift.py"
taskshift --split -n "Fix spelling, then implement pagination, then review authentication"
taskshift --steps < tasks.txt
```

Preview split requests first. `--split` uses explicit transitions such as “, then”. `--steps` takes one nonempty line per task. Steps run sequentially in the same workspace with independent prompts and stop on failure. Include all necessary constraints in each step. Each call incurs its own provider overhead.

### Verify and escalate

```sh
taskshift --check "python3 -m unittest discover -s tests" --escalate --learn "Fix the parser bug"
```

Supply a trusted local command. It runs **outside the provider sandbox** without a shell after a successful provider call. A failed check can trigger one higher-tier attempt on the same provider, followed by another check. The retry sees the workspace and a failure notice. Check output stays local. Use this for reversible, repeatable tasks. Provider errors never trigger a retry. A passing check only verifies what the command covers.

With `--learn`, three failures among the five latest checked attempts for a model, tier and task category promote future matching requests one tier. This history spans projects sharing a settings directory. Use `TASKSHIFT_HOME` to isolate projects.

### Usage and budgets

```sh
taskshift --report "Summarize the README"
taskshift --stats today
taskshift --stats month --json
taskshift --watch
taskshift --daily-tokens 100000 --monthly-tokens 2000000 "Review the diff"
taskshift -p claude --budget 0.50 --report "Explain this project"
```

Tracked calls buffer the answer until completion. The dashboard shows reported input including cached reads, cached reads separately, output, known USD, and passed/failed checks. Ollama CLI totals are unknown. Codex needs your own model prices. Claude may supply an estimate. Subscription quotas and bills can differ.

Daily and monthly targets use local calendar dates and check **before** each attempt. A running call or concurrent calls can exceed a target. Missing measurements in the period block further calls under the corresponding target. Interrupted, native and untracked calls may be absent. Claude's [per-call budget](https://code.claude.com/docs/en/cli-reference) is also approximate.

Sessions and reports track by default. Use `--track` for other calls or `--no-track` to disable recording. Checks and targets require tracking. The SQLite file `usage.sqlite3` next to your settings stores dates, routing labels, counts, estimates and status. Taskshift saves no prompts or answers there. Providers have their own history policies. Pipe sensitive prompts over stdin to avoid shell history.

## Configuration

Example settings with optional cross-provider routing. Replace the illustrative price entry with your model ID and actual USD rates per million **uncached input, cached input, output** tokens. Missing Codex prices are filled in on the next tracked call after adding rates.

```json
{
  "provider": "codex",
  "policy": "balanced",
  "track": true,
  "context": 4000,
  "routes": {"fast": "ollama", "balanced": "codex", "deep": "claude"},
  "rates": {"example-model": [2, 0.5, 8]}
}
```

Only `--auto` activates the routes map. Unmapped tiers use the selected provider. Review destinations with `taskshift --auto -n "your task"`. A provider change clears conversation history, but workspace files remain available. Ollama uses `qwen2.5-coder:7b` by default and may download it. It generates text without an agent tool loop.

Override models using `TASKSHIFT_<PROVIDER>_<TIER>`, for example `TASKSHIFT_OLLAMA_FAST` or `TASKSHIFT_CODEX_DEEP`. Set `TASKSHIFT_PROVIDER` and `TASKSHIFT_POLICY` to override saved defaults. Optional settings include `repo`, `learn`, `daily_tokens`, `monthly_tokens`, `daily_usd` and `monthly_usd`.

## Contribute

Run `python3 -m unittest discover -s tests -v`. Tests use stand-in CLIs and need no account. For routing changes include a sanitized prompt and expected tier. Measure quality and usage on representative tasks before assuming savings.

[MIT license](LICENSE)
