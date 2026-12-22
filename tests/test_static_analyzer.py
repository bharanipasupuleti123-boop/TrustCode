"""Tests for AST-based static analysis evidence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.verification.static_analyzer import analyze_source


class StaticAnalyzerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.source_file = Path(self.temp_dir.name) / "sample.py"

    def test_reports_functions_classes_imports_and_locations(self) -> None:
        self.source_file.write_text(
            "import json\n"
            "from pathlib import Path as FilePath\n"
            "\n"
            "class Store:\n"
            "    pass\n"
            "\n"
            "async def fetch(item_id):\n"
            "    return item_id\n"
            "\n"
            "def total(left, right=0):\n"
            "    return left + right\n",
            encoding="utf-8",
        )

        findings = analyze_source(self.source_file)
        by_type = {}
        for finding in findings:
            by_type.setdefault(finding["evidence_type"], []).append(finding)

        self.assertEqual(len(by_type["function"]), 2)
        self.assertEqual(len(by_type["class"]), 1)
        self.assertEqual(len(by_type["import"]), 2)
        self.assertEqual(by_type["function"][0]["line_start"], 7)
        self.assertEqual(by_type["function"][1]["line_start"], 10)
        self.assertEqual(by_type["class"][0]["line_start"], 4)
        self.assertIn("json", by_type["import"][0]["finding"])
        self.assertIn("pathlib", by_type["import"][1]["finding"])
        self.assertEqual(findings[0]["evidence_type"], "structure")

        for finding in findings:
            self.assertEqual(finding["source_tool"], "python.ast")
            self.assertIsNotNone(finding["source_tool_version"])
            self.assertIsNone(finding["requirement_id"])
            self.assertEqual(finding["relationship"], "OBSERVES")

    def test_syntax_error_is_separate_from_ordinary_findings(self) -> None:
        self.source_file.write_text("def broken(:\n    pass\n", encoding="utf-8")

        findings = analyze_source(self.source_file)

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["evidence_type"], "syntax_error")
        self.assertEqual(findings[0]["severity"], "ERROR")
        self.assertEqual(findings[0]["line_start"], 1)
        if findings[0]["line_end"] is not None:
            self.assertGreaterEqual(
                findings[0]["line_end"],
                findings[0]["line_start"],
            )

    def test_missing_file_is_reported_as_analyzer_error(self) -> None:
        findings = analyze_source(self.source_file)

        self.assertEqual(findings[0]["evidence_type"], "analyzer_error")
        self.assertEqual(findings[0]["severity"], "ERROR")
        self.assertIn("does not exist", findings[0]["finding"])

    def test_analyzer_does_not_execute_submitted_code(self) -> None:
        marker_file = Path(self.temp_dir.name) / "executed.txt"
        self.source_file.write_text(
            "from pathlib import Path\n"
            f"Path({str(marker_file)!r}).write_text('executed')\n"
            "def target():\n"
            "    return 1\n",
            encoding="utf-8",
        )

        findings = analyze_source(self.source_file)

        self.assertTrue(findings)
        self.assertFalse(marker_file.exists())

    def test_non_utf8_source_is_reported(self) -> None:
        self.source_file.write_bytes(b"\xff")

        findings = analyze_source(self.source_file)

        self.assertEqual(findings[0]["evidence_type"], "analyzer_error")
        self.assertEqual(findings[0]["severity"], "ERROR")
        self.assertIn("Could not read", findings[0]["finding"])

    def test_honors_python_source_encoding_declaration(self) -> None:
        self.source_file.write_bytes(
            b"# coding: latin-1\nname = 'caf\xe9'\ndef target():\n    return name\n",
        )

        findings = analyze_source(self.source_file)

        self.assertEqual(findings[0]["evidence_type"], "structure")
        self.assertTrue(
            any(item["evidence_type"] == "function" for item in findings),
        )

    def test_reports_suspicious_execution_subprocess_and_deserialization_patterns(self) -> None:
        self.source_file.write_text(
            "import pickle, subprocess, yaml\n"
            "def inspect(value):\n"
            "    eval(value)\n"
            "    exec(value)\n"
            "    subprocess.run(value)\n"
            "    subprocess.run(value, shell=True)\n"
            "    pickle.loads(value)\n"
            "    yaml.load(value)\n"
            "    yaml.load(value, Loader=yaml.SafeLoader)\n",
            encoding="utf-8",
        )

        findings = analyze_source(self.source_file)
        by_type = {item["finding_type"]: item for item in findings if "finding_type" in item}

        self.assertIn("dynamic_code_execution", by_type)
        self.assertIn("unsafe_subprocess", by_type)
        self.assertIn("shell_execution", by_type)
        self.assertIn("unsafe_deserialization", by_type)
        for finding_type in (
            "dynamic_code_execution",
            "unsafe_subprocess",
            "shell_execution",
            "unsafe_deserialization",
        ):
            finding = by_type[finding_type]
            self.assertTrue(finding["finding_id"])
            self.assertEqual(finding["requirement_id"], None)
            self.assertGreaterEqual(finding["confidence"], 0.0)
            self.assertGreaterEqual(finding["line_start"], 1)


if __name__ == "__main__":
    unittest.main()
