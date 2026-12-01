import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from pandas import DataFrame

from ssp_project.executor import (
    ComparatorReports,
    SCAN_COLUMNS,
    read_comparator_reports,
    scan_dockerfile_zip,
    write_rule_report,
    write_scan_csv,
)


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.names = self.root / "names.txt"
        self.requirements = self.root / "requirements.txt"
        self.rules = self.root / "rules.txt"
        self.archive = self.root / "dockerfiles.zip"
        self.results = self.root / "scan.csv"

    def write_zip(self, files):
        with ZipFile(self.archive, "w") as archive:
            for name, content in files.items():
                archive.writestr(name, content)

    def test_read_comparator_reports_decodes_quoted_requirements(self):
        self.names.write_text("Images, builds\n", encoding="utf-8")
        self.requirements.write_text(
            '"Images, builds","4.2 Pin images, including base images"\n', encoding="utf-8"
        )
        self.assertEqual(read_comparator_reports(self.names, self.requirements), ComparatorReports(
            ("Images, builds",), (("Images, builds", "4.2 Pin images, including base images"),),
        ))

    def test_read_comparator_reports_recognizes_both_messages(self):
        self.names.write_text("NO DIFFERENCES IN REGARDS TO ELEMENT NAMES\n", encoding="utf-8")
        self.requirements.write_text("NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS\n", encoding="utf-8")
        self.assertEqual(read_comparator_reports(self.names, self.requirements), ComparatorReports((), ()))

    def test_read_comparator_reports_rejects_malformed_rows(self):
        self.names.write_text("Images\n", encoding="utf-8")
        for content in ("", "Images,no valid,record\n", 'Images,"unterminated'):
            with self.subTest(content=content):
                self.requirements.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "requirements.txt"):
                    read_comparator_reports(self.names, self.requirements)

    def test_rule_report_distinguishes_all_three_modes(self):
        for reports, expected in (
            (ComparatorReports((), ()), b"NO DIFFERENCES FOUND\n"),
            (ComparatorReports(("Container images and builds",), ()), b"NO MAPPING FOUND\n"),
            (ComparatorReports((), (("Container users and privileges", "2.10 Enable user namespace support"),)),
             b"NO MAPPING FOUND\n"),
            (ComparatorReports((), (
                ("Images", "4.9 Ensure that COPY is used instead of ADD in Dockerfiles"),
                ("Users", "4.1 Ensure that a user for the container has been created"),
                ("Users", "4.12 Ensure that a user for the container has been created."),
                ("Users", "2.10 Enable user namespace support"),
            )), b"DL3002\nDL3020\n"),
        ):
            with self.subTest(reports=reports):
                write_rule_report(reports, self.rules)
                self.assertEqual(self.rules.read_bytes(), expected)

    def test_scan_both_fallbacks_counts_all_findings_per_archive_member(self):
        first = "FROM alpine:latest\n"
        second = "# backup\nFROM scratch\n"
        self.write_zip({"src/Dockerfile": first, "42.txt": second, "README.txt": "Course notes\n"})
        findings = [
            subprocess.CompletedProcess([], 0, b"[]", b""),
            subprocess.CompletedProcess([], 0, json.dumps([
                {"code": "DL3007", "level": "warning"},
                {"code": "DL3007", "level": "warning"},
                {"code": "SC2086", "level": "info"},
            ]).encode(), b""),
        ]
        for message in ("NO DIFFERENCES FOUND", "NO MAPPING FOUND"):
            with self.subTest(message=message):
                self.rules.write_text(message + "\n", encoding="utf-8")
                with patch("ssp_project.executor.subprocess.run", side_effect=findings) as run:
                    results = scan_dockerfile_zip(self.archive, self.rules)
                self.assertIsInstance(results, DataFrame)
                self.assertEqual(list(results.columns), list(SCAN_COLUMNS))
                self.assertEqual(list(results.itertuples(index=False, name=None)), [
                    ("src/Dockerfile", "info", "SC2086", 1),
                    ("src/Dockerfile", "warning", "DL3007", 2),
                ])
                self.assertEqual([call.kwargs["input"] for call in run.call_args_list], [second.encode(), first.encode()])
                for call in run.call_args_list:
                    self.assertNotIn("--ignore", call.args[0])

    def test_mapped_scan_suppresses_other_rules_and_keeps_default_severity(self):
        self.rules.write_text("DL3002\nDL3057\n", encoding="utf-8")
        self.write_zip({"nested/Dockerfile.test": "FROM scratch\nUSER root\n"})
        findings = [
            {"code": "DL3002", "level": "warning"},
            {"code": "DL3057", "level": "info"},
            {"code": "SC2086", "level": "info"},
            {"code": "DL3007", "level": "warning"},
        ]
        process = subprocess.CompletedProcess([], 0, json.dumps(findings).encode(), b"")
        with patch("ssp_project.executor.subprocess.run", return_value=process) as run:
            results = scan_dockerfile_zip(self.archive, self.rules)
        command = run.call_args.args[0]
        ignored = {value for flag, value in zip(command, command[1:]) if flag == "--ignore"}
        self.assertIn("DL3007", ignored)
        self.assertTrue({"DL3002", "DL3057"}.isdisjoint(ignored))
        self.assertEqual(command[command.index("--info") + 1], "DL3057")
        self.assertEqual(list(results.itertuples(index=False, name=None)), [
            ("nested/Dockerfile.test", "ignore", "DL3057", 1),
            ("nested/Dockerfile.test", "warning", "DL3002", 1),
        ])

    def test_scan_rejects_missing_dockerfiles_and_invalid_rule_report(self):
        self.write_zip({"README.txt": "Course notes\n"})
        self.rules.write_text("NO MAPPING FOUND\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "No Dockerfiles found"):
            scan_dockerfile_zip(self.archive, self.rules)
        self.rules.write_text("NO MAPPING FOUND\nDL3002\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "expected Hadolint rule IDs"):
            scan_dockerfile_zip(self.archive, self.rules)

    def test_scan_reports_hadolint_failure(self):
        self.rules.write_text("NO DIFFERENCES FOUND\n", encoding="utf-8")
        self.write_zip({"Dockerfile": "FROM scratch\n"})
        process = subprocess.CompletedProcess([], 2, b"", b"command failed")
        with patch("ssp_project.executor.subprocess.run", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "status 2 for Dockerfile: command failed"):
                scan_dockerfile_zip(self.archive, self.rules)

    def test_write_scan_csv_has_exact_header_and_quotes_paths(self):
        findings = DataFrame([("sub,dir/Dockerfile", "warning", "DL3007", 2)], columns=SCAN_COLUMNS)
        write_scan_csv(findings, self.results)
        with self.results.open(encoding="utf-8", newline="") as stream:
            self.assertEqual(list(csv.reader(stream)), [
                ["FilePath", "DefaultSeverity", "RULEID", "COUNT"],
                ["sub,dir/Dockerfile", "warning", "DL3007", "2"],
            ])
        write_scan_csv(findings.iloc[:0], self.results)
        self.assertEqual(self.results.read_bytes(), b"FilePath,DefaultSeverity,RULEID,COUNT\n")
