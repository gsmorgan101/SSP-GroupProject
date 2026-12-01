import csv
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import yaml

from ssp_project.comparator import (
    ELEMENT_NAME_REPORT,
    REQUIREMENT_REPORT,
    load_kde_pair,
    main,
    write_element_name_differences,
    write_requirement_differences,
)


class ComparatorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.first = self.root / "first.yaml"
        self.second = self.root / "second.yaml"
        self.names = self.root / ELEMENT_NAME_REPORT
        self.requirements = self.root / REQUIREMENT_REPORT

    def write_yaml(self, path, data):
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def test_load_indexes_by_name(self):
        self.write_yaml(self.first, {"element9": {"name": "Images", "requirements": ["4.2 Pin images"]}})
        self.write_yaml(self.second, {"element1": {"name": "Images", "requirements": ["4.2 Verify images"]}})
        self.assertEqual(
            load_kde_pair(self.first, self.second),
            ({"Images": {"4.2 Pin images"}}, {"Images": {"4.2 Verify images"}}),
        )

    def test_load_rejects_missing_input(self):
        self.write_yaml(self.first, {})
        with self.assertRaisesRegex(ValueError, "Could not read KDE YAML.*second.yaml"):
            load_kde_pair(self.first, self.second)

    def test_load_rejects_invalid_yaml_and_fields(self):
        for content, message in (
            ("element1: [", "Could not read KDE YAML"),
            ("element1: {}\nelement1: {}\n", "Duplicate YAML mapping key"),
            ("[]", "expected a YAML mapping"),
            ("element1: {name: Images}", "must contain name and requirements"),
            ("element1: {name: ' ', requirements: []}", "needs a nonempty, single-line name"),
            ("element1: {name: Images, requirements: [4.2]}", "needs a list of single-line"),
        ):
            with self.subTest(content=content):
                self.first.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    load_kde_pair(self.first, self.first)

    def test_load_rejects_duplicate_element_names(self):
        self.write_yaml(self.first, {
            "element1": {"name": "Images", "requirements": ["4.2 Pin images"]},
            "element9": {"name": " Images ", "requirements": ["4.3 Verify images"]},
        })
        with self.assertRaisesRegex(ValueError, "duplicate element name 'Images'"):
            load_kde_pair(self.first, self.first)

    def test_name_report_lists_added_and_removed_names_in_order(self):
        first = {"Users": {"Use an application user"}, "Images": {"Pin images"}}
        second = {"Images": {"Verify images"}, "Health": {"Define a health check"}}
        write_element_name_differences(first, second, self.names)
        self.assertEqual(self.names.read_bytes(), b"Health\nUsers\n")

    def test_requirement_report_includes_added_removed_and_rewritten_requirements(self):
        first = {"Images, builds": {"4.2 Pin images, including base images", "4.3 Verify images"},
                 "Users": {"4.1 Use an application user"}}
        second = {"Images, builds": {"4.2 Pin all images", "4.3 Verify images"},
                  "Health": {"4.6 Define a health check"}}
        write_requirement_differences(first, second, self.requirements)

        with self.requirements.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows, [
            ["Health", "4.6 Define a health check"],
            ["Images, builds", "4.2 Pin all images"],
            ["Images, builds", "4.2 Pin images, including base images"],
            ["Users", "4.1 Use an application user"],
        ])

    def test_equivalent_yaml_writes_exact_no_difference_messages(self):
        self.write_yaml(self.first, {
            "element1": {"name": "Images", "requirements": ["Verify images", "Pin images"]},
            "element2": {"name": "Health", "requirements": ["Define a health check"]},
        })
        self.write_yaml(self.second, {
            "element1": {"name": "Health", "requirements": ["Define a health check"]},
            "element2": {"name": "Images", "requirements": ["Pin images", "Verify images"]},
        })
        first, second = load_kde_pair(self.first, self.second)
        write_element_name_differences(first, second, self.names)
        write_requirement_differences(first, second, self.requirements)

        self.assertEqual(self.names.read_bytes(), b"NO DIFFERENCES IN REGARDS TO ELEMENT NAMES\n")
        self.assertEqual(self.requirements.read_bytes(), b"NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS\n")

    def test_invalid_second_input_preserves_existing_reports(self):
        self.write_yaml(self.first, {})
        self.second.write_text("[", encoding="utf-8")
        for report in (self.names, self.requirements):
            report.write_text("previous report", encoding="utf-8")

        args = ["comparator", str(self.first), str(self.second), "--output", str(self.root)]
        with patch("sys.argv", args), redirect_stderr(StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                main()

        self.assertEqual(error.exception.code, 2)
        self.assertIn("Could not read KDE YAML", stderr.getvalue())
        for report in (self.names, self.requirements):
            self.assertEqual(report.read_text(encoding="utf-8"), "previous report")
