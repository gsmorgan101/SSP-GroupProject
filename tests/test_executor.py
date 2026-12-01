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
        def lint(command, *, cwd, **kwargs):
            self.assertEqual(command[-2:], ["0", "1"])
            self.assertEqual((Path(cwd) / "0").read_bytes(), second.encode())
            self.assertEqual((Path(cwd) / "1").read_bytes(), first.encode())
            findings = [
                {"file": "1", "code": "DL3007", "level": "warning"},
                {"file": "1", "code": "DL3007", "level": "warning"},
                {"file": "1", "code": "SC2086", "level": "info"},
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps(findings).encode(), b"")

        for message in ("NO DIFFERENCES FOUND", "NO MAPPING FOUND"):
            with self.subTest(message=message):
                self.rules.write_text(message + "\n", encoding="utf-8")
                with patch("ssp_project.executor.subprocess.run", side_effect=lint) as run:
                    results = scan_dockerfile_zip(self.archive, self.rules)
                self.assertIsInstance(results, DataFrame)
                self.assertEqual(results.attrs["dockerfiles_scanned"], 2)
                self.assertEqual(list(results.columns), list(SCAN_COLUMNS))
                self.assertEqual(list(results.itertuples(index=False, name=None)), [
                    ("src/Dockerfile", "info", "SC2086", 1),
                    ("src/Dockerfile", "warning", "DL3007", 2),
                ])
                run.assert_called_once()
                self.assertNotIn("--ignore", run.call_args.args[0])

    def test_mapped_scan_suppresses_other_rules_and_keeps_default_severity(self):
        self.rules.write_text("DL3002\nDL3057\n", encoding="utf-8")
        self.write_zip({"nested/Dockerfile.test": "FROM scratch\nUSER root\n"})
        findings = [
            {"file": "0", "code": "DL3002", "level": "warning"},
            {"file": "0", "code": "DL3057", "level": "info"},
            {"file": "0", "code": "SC2086", "level": "info"},
            {"file": "0", "code": "DL3007", "level": "warning"},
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

    def test_scan_processes_multiple_batches_without_merging_archive_paths(self):
        self.rules.write_text("NO DIFFERENCES FOUND\n", encoding="utf-8")
        dockerfiles = {f"folder/{index}.Dockerfile": f"FROM alpine:latest\n# {index}\n" for index in range(5)}
        self.write_zip(dockerfiles)

        def lint(command, *, cwd, **kwargs):
            findings = [
                {"file": path.name, "code": "DL3007", "level": "warning"}
                for path in Path(cwd).iterdir()
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps(findings).encode(), b"")

        with patch("ssp_project.executor._BATCH_SIZE", 2), patch(
            "ssp_project.executor.subprocess.run", side_effect=lint
        ) as run:
            results = scan_dockerfile_zip(self.archive, self.rules)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(results.attrs["dockerfiles_scanned"], 5)
        self.assertEqual(list(results["FilePath"]), list(dockerfiles))
        self.assertEqual(list(results["COUNT"]), [1] * 5)

    def test_scan_reuses_identical_contents_and_preserves_each_path(self):
        self.rules.write_text("NO MAPPING FOUND\n", encoding="utf-8")
        content = "FROM alpine:latest\n"
        self.write_zip({"a/Dockerfile": content, "b/Dockerfile": content})

        def lint(command, *, cwd, **kwargs):
            self.assertEqual(list(Path(cwd).iterdir()), [Path(cwd) / "0"])
            finding = [{"file": "0", "code": "DL3007", "level": "warning"}]
            return subprocess.CompletedProcess(command, 0, json.dumps(finding).encode(), b"")

        with patch("ssp_project.executor.subprocess.run", side_effect=lint) as run:
            results = scan_dockerfile_zip(self.archive, self.rules)
        run.assert_called_once()
        self.assertEqual(results.attrs["dockerfiles_scanned"], 2)
        self.assertEqual(results.attrs["unique_dockerfiles_scanned"], 1)
        self.assertEqual(list(results.itertuples(index=False, name=None)), [
            ("a/Dockerfile", "warning", "DL3007", 1),
            ("b/Dockerfile", "warning", "DL3007", 1),
        ])

    def test_scan_reports_hadolint_failure(self):
        self.rules.write_text("NO DIFFERENCES FOUND\n", encoding="utf-8")
        self.write_zip({"Dockerfile": "FROM scratch\n"})
        process = subprocess.CompletedProcess([], 2, b"", b"command failed")
        with patch("ssp_project.executor.subprocess.run", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "status 2 in the batch starting at Dockerfile: command failed"):
                scan_dockerfile_zip(self.archive, self.rules)

    def test_scan_retries_hadolint_workdir_crash_without_losing_other_findings(self):
        self.rules.write_text("NO MAPPING FOUND\n", encoding="utf-8")
        valid = "FROM alpine:latest\n"
        short_workdir = 'FROM alpine:latest\nWORKDIR "K"\n'
        self.write_zip({"a/Dockerfile": valid, "b/Dockerfile": short_workdir, "c/Dockerfile": short_workdir})

        def lint(command, *, cwd, **kwargs):
            files = sorted(Path(cwd).iterdir())
            contents = [path.read_bytes() for path in files]
            if short_workdir.encode() in contents:
                return subprocess.CompletedProcess(command, 1, b"", b"Index too large: Hadolint.Rule.DL3000")
            findings = [{"file": files[0].name, "code": "DL3007", "level": "warning"}]
            if contents[0] != valid.encode():
                self.assertEqual(contents[0], b"FROM alpine:latest\nWORKDIR ./K\n")
                findings.append({"file": files[0].name, "code": "DL3000", "level": "error"})
            return subprocess.CompletedProcess(command, 0, json.dumps(findings).encode(), b"")

        with patch("ssp_project.executor.subprocess.run", side_effect=lint) as run, self.assertLogs(
            "ssp_project.executor", level="WARNING"
        ):
            results = scan_dockerfile_zip(self.archive, self.rules)
        self.assertEqual(run.call_count, 4)
        self.assertEqual(list(results.itertuples(index=False, name=None)), [
            ("a/Dockerfile", "warning", "DL3007", 1),
            ("b/Dockerfile", "error", "DL3000", 1),
            ("b/Dockerfile", "warning", "DL3007", 1),
            ("c/Dockerfile", "error", "DL3000", 1),
            ("c/Dockerfile", "warning", "DL3007", 1),
        ])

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
