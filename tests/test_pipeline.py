from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from ssp_project.extractor import Document
from ssp_project.pipeline import run_pipeline


class PipelineTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.archive = self.root / "dockerfiles.zip"
        self.output = self.root / "results"
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("sample/Dockerfile", "FROM scratch\nUSER root\n")
        self.documents = (
            Document(self.root / "old.pdf", (
                "4.10 Ensure secrets are not stored in Dockerfiles\n(Manual)\nProfile Applicability:",
            )),
            Document(self.root / "new.pdf", (
                "4.1 Ensure that a user for the container has been created\n(Manual)\nProfile Applicability:",
            )),
        )

    def run_with_model_and_hadolint(self, process):
        with (
            patch("ssp_project.pipeline.validate_documents", return_value=self.documents),
            patch("ssp_project.extractor._select_topics", return_value=["User"] * 3),
            patch("ssp_project.executor.subprocess.run", return_value=process),
        ):
            return run_pipeline(
                *(document.path for document in self.documents), self.archive, self.output,
                hadolint=sys.executable,
            )

    def test_pipeline_produces_all_artifacts_and_applies_mapped_rule(self):
        process = subprocess.CompletedProcess(
            [], 0, b'[{"file":"0","code":"DL3002","level":"warning"}]', b"",
        )
        paths = self.run_with_model_and_hadolint(process)
        self.assertEqual([path.name for path in paths], [
            "1-old-kdes.yaml", "2-new-kdes.yaml", "gemma-responses.txt", "element-name-differences.txt",
            "requirement-differences.txt", "hadolint-rules.txt", "scan-results.csv",
        ])
        self.assertTrue(all(path.is_file() for path in paths))
        self.assertEqual((self.output / "hadolint-rules.txt").read_bytes(), b"DL3002\n")
        self.assertEqual(
            (self.output / "scan-results.csv").read_bytes(),
            b"FilePath,DefaultSeverity,RULEID,COUNT\nsample/Dockerfile,warning,DL3002,1\n",
        )

    def test_scan_failure_preserves_previous_artifacts(self):
        self.output.mkdir()
        previous = self.output / "scan-results.csv"
        previous.write_bytes(b"previous scan\n")
        process = subprocess.CompletedProcess([], 2, b"", b"scan failed")
        with self.assertRaisesRegex(RuntimeError, "scan failed"):
            self.run_with_model_and_hadolint(process)
        self.assertEqual(list(self.output.iterdir()), [previous])
        self.assertEqual(previous.read_bytes(), b"previous scan\n")
