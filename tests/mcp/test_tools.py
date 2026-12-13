import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from incidentscribe.mcp_servers import git_server, logs_server

ROOT = Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location("simulate", ROOT / "scripts" / "simulate.py")
simulator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(simulator)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.scenarios = simulator.generate(self.root)
        config = ModuleType("incidentscribe.config")
        config.settings = SimpleNamespace(
            logs_path=self.root / "logs", repo_path=self.root / "repo"
        )
        self.config_patch = patch.dict(sys.modules, {"incidentscribe.config": config})
        self.config_patch.start()

    def tearDown(self):
        self.config_patch.stop()
        self.tmp.cleanup()

    def test_search_and_summary(self):
        result = logs_server.search_logs("payments", "db pool", limit=2)
        self.assertEqual(len(result["lines"]), 2)
        self.assertTrue(result["truncated"])
        summary = logs_server.error_summary("payments")
        self.assertEqual(summary["total"], 20)
        self.assertEqual(summary["errors"][0]["count"], 5)
        self.assertEqual(logs_server.search_logs("payments", "not present")["lines"], [])

    def test_git_tools(self):
        commits = git_server.recent_commits("payments")["commits"]
        self.assertEqual(len(commits), 4)
        sha = self.scenarios[0]["commit_sha"]
        self.assertIn("db_pool_size_lowered", git_server.show_diff(sha)["diff"])
        self.assertTrue(git_server.show_diff(sha, max_lines=1)["truncated"])

    def test_rejects_invalid_arguments(self):
        with self.assertRaises(ValueError):
            logs_server.search_logs("../repo", "")
        with self.assertRaises(ValueError):
            git_server.show_diff("--help")
        with self.assertRaises(ValueError):
            git_server.recent_commits("../repo")
