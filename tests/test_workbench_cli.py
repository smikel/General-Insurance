"""Smoke test the consolidated launcher without any external data."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "general_insurance", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


class WorkbenchCLI(unittest.TestCase):
    def test_root_help_exposes_all_workflows(self):
        out = cli("--help")
        self.assertEqual(out.returncode, 0, out.stderr)
        for name in ("retail", "commercial", "reserving", "statistics"):
            self.assertIn(name, out.stdout)

    def test_unknown_workflow_keeps_nonzero_exit(self):
        out = cli("not-a-workflow")
        self.assertEqual(out.returncode, 2)
        self.assertIn("invalid choice", out.stderr)

    def test_commercial_example_uses_actual_original_command(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "example"
            out = cli("commercial", "--example", "--out", str(destination))
            self.assertEqual(out.returncode, 0, out.stderr)
            manifest = json.loads((destination / "manifest.json").read_text())
            self.assertEqual(manifest["holdout_status"], "not performed (arithmetic pilot)")
            self.assertIn("raw,exposure_loss,1250000.0", (destination / "indications.csv").read_text(encoding="utf-8-sig"))
            repeat = cli("commercial", "--example", "--out", str(destination))
            self.assertEqual(repeat.returncode, 2)
            self.assertEqual(json.loads((destination / "manifest.json").read_text()), manifest)


if __name__ == "__main__":
    unittest.main()
