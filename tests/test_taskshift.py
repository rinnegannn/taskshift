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
        self.env = {"PATH": tmp.name}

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
