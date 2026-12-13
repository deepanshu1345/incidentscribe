"""Exercise the simulator against disposable directories and real git commits."""

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "simulate", Path(__file__).resolve().parents[2] / "scripts" / "simulate.py"
)
simulator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(simulator)


class SimulatorTests(unittest.TestCase):
    def test_generate_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            records = simulator.generate(root)
            self.assertEqual(len(records), 10)
            self.assertEqual(
                {r["service"] for r in records}, {"payments", "search", "notifications"}
            )
            self.assertEqual(records, json.loads((root / "scenarios.json").read_text()))
            payloads = json.loads((root / "alerts.json").read_text())
            self.assertEqual(len(payloads), 10)
            self.assertTrue(all(len(p["payload"]["alerts"]) == 20 for p in payloads))
            for record in records:
                subprocess.run(
                    [
                        "git",
                        "-C",
                        str(root / "repo"),
                        "cat-file",
                        "-e",
                        record["commit_sha"] + "^{commit}",
                    ],
                    check=True,
                )
                self.assertIn(
                    record["message"], (root / "logs" / record["service"] / "app.log").read_text()
                )
            self.assertEqual(len(simulator.generate(root)), 10)

    def test_refuses_to_delete_unmanaged_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "logs").mkdir()
            (root / "logs" / "important").write_text("keep")
            with self.assertRaises(RuntimeError):
                simulator.generate(root)
            self.assertEqual((root / "logs" / "important").read_text(), "keep")
