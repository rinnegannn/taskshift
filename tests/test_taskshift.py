import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import taskshift

SCRIPT = Path(taskshift.__file__)


class Routing(unittest.TestCase):
    def test_examples(self):
        for tier, prompts in {
            "fast": ["Fix spelling", "Rename a local variable", "Write a commit message",
                     "Explain this regex", "Add a docstring", "Reformat JSON"],
            "balanced": ["Implement pagination", "Can you help?", "Debug a formatting bug",
                         "Add tests", "Build a landing page", "Summarize " + "x" * 700],
            "deep": ["Review OAuth", "Fix a production typo", "Investigate flaky tests",
                     "Diagnose a race condition", "Migrate the database", "Design an API",
                     "Build, test, review and deploy"],
        }.items():
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertEqual(taskshift.classify(prompt)[0], tier)

    def test_factual_questions(self):
        self.assertEqual(taskshift.classify("Name one technique to prevent deadlocks.")[0], "fast")
        self.assertEqual(taskshift.classify("What is a deadlock?")[0], "fast")
        self.assertEqual(taskshift.classify("What is causing our deadlocks?")[0], "deep")
        self.assertEqual(taskshift.classify("What is our production status?")[0], "deep")

    def test_policies(self):
        self.assertEqual(taskshift.classify("What is a list?", "economy")[0], "fast")
        self.assertEqual(taskshift.classify("Review PR", "quality")[0], "deep")
        self.assertEqual(taskshift.classify("Check billing", "economy")[0], "deep")


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {"PATH": tmp.name, "TASKSHIFT_HOME": tmp.name}

    def fake(self, name, body):
        path = self.root / name
        path.write_text(f"#!{sys.executable}\nimport sys, json\n" + body)
        path.chmod(0o755)

    def cli(self, *args, prompt="Fix typo"):
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env,
                              text=True, input=prompt, capture_output=True)

    def test_preview_offline(self):
        result = self.cli("-n", prompt="Fix typo in private text")
        self.assertNotIn("private", result.stdout)
        self.assertIn('model_reasoning_effort="low"', json.loads(result.stdout)["command"])

    def test_override(self):
        self.env["TASKSHIFT_CLAUDE_DEEP"] = "custom"
        data = json.loads(self.cli("-n", "-p", "claude", "--tier", "deep").stdout)
        self.assertEqual(data["model"], "custom")

    def test_provider_preference_and_exit_status(self):
        for name in ("codex", "claude"):
            self.fake(name, "print(sys.argv[0]); sys.exit(7)")
        result = self.cli()
        self.assertIn("codex", result.stdout)
        self.assertEqual(result.returncode, 7)

    def test_literal_stdin(self):
        self.fake("codex", "print(json.dumps([sys.argv[1:],sys.stdin.read()]))")
        prompt = "--model fake\n$(echo hi) 'ü'"
        args, text = json.loads(self.cli("--read-only", prompt=prompt).stdout)
        self.assertEqual(text, prompt)
        self.assertIn("read-only", args)
        self.assertEqual(args[-1], "-")

    def test_claude_only(self):
        self.fake("claude", "print(json.dumps(sys.argv[1:]))")
        args = json.loads(self.cli("--budget", "0.50").stdout)
        self.assertEqual(args, ["--model", "haiku", "-p", "--max-budget-usd", "0.50"])

    def test_codex_report(self):
        self.fake("codex", """print(json.dumps({"type":"item.completed",
            "item":{"type":"agent_message","text":"answer"}}))
print(json.dumps({"type":"turn.completed","usage":{"output_tokens":3}}))""")
        result = self.cli("--report")
        self.assertEqual(result.stdout, "answer\n")
        self.assertIn('"output_tokens": 3', result.stderr)
        self.assertEqual(result.returncode, 0)

    def test_claude_report(self):
        self.fake("claude", 'print(json.dumps({"result":"done","total_cost_usd":0.1}))')
        result = self.cli("--report")
        self.assertEqual(result.stdout, "done\n")
        self.assertIn('"total_cost_usd": 0.1', result.stderr)

    def test_no_silent_fallback(self):
        self.fake("claude", 'print("unexpected")')
        result = self.cli("-p", "codex")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)

    def test_invalid_arguments(self):
        for args in [("--budget", "1"), ("-p", "claude", "--budget", "NaN"),
                     ("-p", "claude", "--read-only"), ("--chat",)]:
            self.assertEqual(self.cli("-n", *args).returncode, 2)
        self.assertEqual(self.cli("-n", prompt=" ").returncode, 2)

    def config(self, **settings):
        (self.root / "config.json").write_text(json.dumps(settings))

    def codex(self):
        self.fake("codex", '''print(json.dumps({"type":"item.completed",
    "item":{"type":"agent_message","text":sys.stdin.read()}}))
print(json.dumps({"type":"turn.completed","usage":
    {"input_tokens":100,"cached_input_tokens":50,"output_tokens":20}}))''')

    def stats(self):
        return json.loads(self.cli("--stats", "--json").stdout)

    def test_money_and_privacy(self):
        self.codex()
        self.config(rates={"gpt-6-luna": [2, 1, 10]})
        self.cli("--report", prompt="Fix typo confidential-123")
        row, = self.stats()
        self.assertAlmostEqual(row["usd"], 0.00035)
        self.assertEqual(row["cached"], 50)
        self.assertNotIn(b"confidential-123", (self.root / "usage.sqlite3").read_bytes())
        self.assertNotEqual(self.cli("--daily-usd", "0.0003").returncode, 0)
        self.assertEqual(self.stats()[0]["calls"], 1)

    def test_missing_rates(self):
        self.codex()
        result = self.cli("--monthly-usd", "1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.stats(), [])

    def test_tokens_count_cache_once(self):
        self.codex()
        for expected in [0, 0, 1]:
            self.assertEqual(self.cli("--monthly-tokens", "121").returncode, expected)
        self.assertEqual(self.stats()[0]["calls"], 2)

    def test_escalate_once_and_learn(self):
        self.codex()
        self.fake("verify", "sys.exit(1)")
        for _ in range(3):
            result = self.cli("--check", "verify", "--escalate")
            self.assertEqual(result.returncode, 1)
            self.assertIn("verification failed", result.stderr)
        self.assertEqual(sum(row["failed"] for row in self.stats()), 6)
        self.assertEqual(json.loads(self.cli("-n", "--learn").stdout)["tier"], "balanced")
        self.assertEqual(json.loads(self.cli("-n").stdout)["tier"], "fast")

    def test_failed_provider_never_retried(self):
        self.fake("codex", "sys.exit(9)")
        self.fake("verify", "sys.exit(1)")
        self.assertEqual(self.cli("--check", "verify", "--escalate").returncode, 9)
        self.assertEqual(self.stats()[0]["calls"], 1)

    def test_automatic_routes_and_steps(self):
        self.config(routes={"fast": "ollama", "deep": "claude"})
        result = self.cli("--auto", "--steps", "--split", "-n",
                          prompt="Fix a typo, then implement an endpoint\nReview OAuth")
        self.assertEqual([json.loads(s)["provider"] for s in result.stdout.splitlines()],
                         ["ollama", "codex", "claude"])
        self.assertEqual(self.stats(), [])

    def test_standalone(self):
        cmd = json.loads(self.cli("--standalone", "-n").stdout)["command"]
        self.assertIn("read-only", cmd)
        self.assertIn("--ephemeral", cmd)
        self.assertTrue(self.cli("--standalone", "--check", "verify", "-n").returncode)

    def test_context(self):
        self.assertEqual(taskshift.with_context("now", [("old", "reply")], 1), "now")
        self.assertIn("old", taskshift.with_context("now", [("old", "reply")], 100))

    def test_claude_cache(self):
        usage = dict(input_tokens=25, output_tokens=5, cache_read_input_tokens=20,
                     cache_creation_input_tokens=10)
        self.assertEqual(taskshift.measure("claude", "haiku", usage, 0.1, {}),
                         (55, 20, 5, 0.1))

    def test_compact_and_check(self):
        self.codex()
        self.fake("verify", "sys.exit(0)")
        result = self.cli("--check", "verify", "--compact", prompt="one\n\n\ntwo")
        self.assertEqual(result.stdout, "one\n\ntwo\n")
        self.assertEqual(self.stats()[0]["passed"], 1)

    def test_ollama(self):
        self.fake("ollama", "print(sys.stdin.read())")
        self.assertEqual(self.cli("-p", "ollama").stdout, "Fix typo\n")
        self.assertTrue(self.cli("-p", "ollama", "--daily-tokens", "10").returncode)

    def test_no_track(self):
        self.codex()
        self.config(track=True)
        result = self.cli("--report", "--no-track")
        self.assertIn("output_tokens", result.stderr)
        self.assertFalse((self.root / "usage.sqlite3").exists())

    def test_backfill(self):
        self.codex()
        self.cli("--track")
        self.config(rates={"gpt-6-luna": [2, 1, 10]})
        self.assertEqual(self.cli("--daily-usd", "1").returncode, 0)
        self.assertAlmostEqual(self.stats()[0]["usd"], 0.0007)

    def test_session(self):
        from unittest.mock import patch
        import io
        self.codex()
        output = io.StringIO()
        with patch.object(taskshift, "HOME", self.root), patch.object(taskshift, "CONFIG", self.root / "config.json"), \
                patch.dict(os.environ, self.env, clear=True), patch("sys.stdin.isatty", return_value=True), \
                patch("sys.stdout", output), patch("sys.stderr", io.StringIO()), \
                patch("builtins.input", side_effect=["Fix typo", "follow up", "/clear", "fresh", "/exit"]):
            self.assertEqual(taskshift.main([]), 0)
        self.assertIn("Previous conversation:", output.getvalue())
        self.assertTrue(output.getvalue().endswith("\nfresh\n"))
        self.assertEqual({r["tier"] for r in self.stats()}, {"fast", "balanced"})

    def test_bash_session_shortcut(self):
        import shutil
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("Bash unavailable")
        self.fake("taskshift", "print(json.dumps(sys.argv[1:]))")
        result = subprocess.run(
            [bash, "--noprofile", "--norc", "-c",
             'source shell/taskshift.sh && /ts && /ts -n "Fix a typo"'],
            cwd=SCRIPT.parent, env=self.env, text=True, capture_output=True, check=True)
        self.assertEqual([json.loads(line) for line in result.stdout.splitlines()],
                         [[], ["-n", "Fix a typo"]])
