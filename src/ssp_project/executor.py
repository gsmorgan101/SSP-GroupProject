"""Map comparator reports to Hadolint diagnostics and scan a Dockerfile ZIP."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import dataclass
from functools import partial
from itertools import islice
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
from shutil import which
import subprocess
from sys import intern
from tempfile import TemporaryDirectory
from typing import Iterator
from zipfile import BadZipFile, ZipFile

from pandas import DataFrame

from .comparator import NO_ELEMENT_NAME_DIFFERENCES, NO_REQUIREMENT_DIFFERENCES


NO_DIFFERENCES = "NO DIFFERENCES FOUND"
NO_MAPPING = "NO MAPPING FOUND"
RULE_REPORT = "hadolint-rules.txt"
SCAN_REPORT = "scan-results.csv"
SCAN_COLUMNS = ("FilePath", "DefaultSeverity", "RULEID", "COUNT")

# Match titles because CIS recommendations can be renumbered across releases.
_DOCKERFILE_RULES = {
    "ensure that a user for the container has been created": "DL3002",
    "ensure that containers use only trusted base images": "DL3026",
    "ensure that unnecessary packages are not installed in the container": "DL3015",
    "ensure that healthcheck instructions have been added to container images": "DL3057",
    "ensure update instructions are not used alone in dockerfiles": "DL3009",
    "ensure that copy is used instead of add in dockerfiles": "DL3020",
}
_CIS_NUMBER = re.compile(r"^\d+(?:\.\d+)+\s+")
_RULE_ID = re.compile(r"(?:DL|SC)\d{4}")
_DOCKERFILE_NAME = re.compile(r"(?:^|[._-])dockerfile(?:$|[.\d_-])", re.IGNORECASE)
_DOCKERFILE_START = re.compile(rb"\A(?:[ \t]*(?:#[^\r\n]*)?\r?\n)*[ \t]*(?:FROM|ARG)[ \t]+", re.IGNORECASE)
_SHORT_WORKDIR = re.compile(
    rb"""^([ \t]*(?:ONBUILD[ \t]+)?WORKDIR[ \t]+)("[A-Za-z]?"|'[A-Za-z]?'|[A-Za-z])(?=[ \t]*\r?$)""",
    re.MULTILINE | re.IGNORECASE,
)
# Native rule range in Hadolint 2.15.1. The JSON allowlist also covers ShellCheck
# diagnostics and any additional rules available in a different Hadolint version.
_NATIVE_RULES = {"DL1001"} | {
    f"DL{number}" for number in (*range(3000, 3068), *range(4000, 4007))
} - {"DL3005", "DL3017", "DL3031", "DL3039", "DL4002"}
_DEFAULT_IGNORED_RULES = {"DL1001", "DL3057"}
_BATCH_SIZE = 512
_MAX_WORKERS = 4
_PROGRESS_INTERVAL = 25_000
_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ComparatorReports:
    element_names: tuple[str, ...]
    requirements: tuple[tuple[str, str], ...]


def read_comparator_reports(names_path: Path, requirements_path: Path) -> ComparatorReports:
    """Load one-name-per-line and two-column requirement reports from Task 2."""
    names = tuple(line.strip() for line in names_path.read_text(encoding="utf-8").splitlines())
    if names == (NO_ELEMENT_NAME_DIFFERENCES,):
        names = ()
    elif not names or not all(names) or NO_ELEMENT_NAME_DIFFERENCES in names:
        raise ValueError(f"{names_path}: expected one element name per line or the no-difference message")

    with requirements_path.open(encoding="utf-8", newline="") as stream:
        try:
            rows = list(csv.reader(stream, strict=True))
        except csv.Error as exc:
            raise ValueError(f"{requirements_path}: invalid requirement CSV: {exc}") from exc
    if rows == [[NO_REQUIREMENT_DIFFERENCES]]:
        return ComparatorReports(names, ())
    if not rows or any(len(row) != 2 or not all(field.strip() for field in row) for row in rows):
        raise ValueError(f"{requirements_path}: expected NAME,REQU rows or the no-difference message")
    requirements = tuple((name.strip(), requirement.strip()) for name, requirement in rows)
    return ComparatorReports(names, requirements)


def write_rule_report(reports: ComparatorReports, output: Path) -> None:
    """Write deduplicated Hadolint rule IDs or the required scan-mode message."""
    rules = set()
    for _, requirement in reports.requirements:
        title = " ".join(_CIS_NUMBER.sub("", requirement).casefold().split()).rstrip(".")
        if title in _DOCKERFILE_RULES:
            rules.add(_DOCKERFILE_RULES[title])

    if rules:
        lines = sorted(rules)
    else:
        lines = [NO_MAPPING if reports.element_names or reports.requirements else NO_DIFFERENCES]
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _read_rule_report(path: Path) -> set[str] | None:
    rules = path.read_text(encoding="utf-8").splitlines()
    if rules in ([NO_DIFFERENCES], [NO_MAPPING]):
        return None
    if not rules or any(not _RULE_ID.fullmatch(rule) for rule in rules):
        raise ValueError(f"{path}: expected Hadolint rule IDs or one of the scan-mode messages")
    return set(rules)


def _dockerfiles(archive: ZipFile) -> Iterator[tuple[str, bytes]]:
    seen = set()
    for member in sorted(archive.infolist(), key=lambda member: member.filename):
        member_name = member.filename.replace("\\", "/")
        if member.is_dir() or member_name.startswith("__MACOSX/"):
            continue
        path = PurePosixPath(member_name)
        if "__MACOSX" in path.parts:
            continue

        named_dockerfile = bool(_DOCKERFILE_NAME.search(path.name))
        if not named_dockerfile and path.suffix.casefold() not in {"", ".txt"}:
            continue
        content = archive.read(member)
        if not named_dockerfile and not _DOCKERFILE_START.match(content):
            continue

        name = path.as_posix()
        if name in seen:
            raise ValueError(f"Duplicate Dockerfile path in ZIP: {name}")
        seen.add(name)
        yield name, content


def _group_dockerfiles(archive_path: Path) -> dict[bytes, list[str]]:
    groups: dict[bytes, list[str]] = {}
    with ZipFile(archive_path) as archive:
        for path, content in _dockerfiles(archive):
            groups.setdefault(content, []).append(path)
    return groups


def _batches(dockerfiles: Iterator[tuple[bytes, list[str]]]) -> Iterator[list[tuple[bytes, list[str]]]]:
    while batch := list(islice(dockerfiles, _BATCH_SIZE)):
        yield batch


def _run_batch(command: list[str], environment: dict[str, str], contents: list[bytes]) -> subprocess.CompletedProcess:
    # Use short, generated filenames to stay below command-line limits and to
    # keep archive member paths out of the temporary filesystem.
    with TemporaryDirectory() as directory:
        names = []
        for index, content in enumerate(contents):
            filename = str(index)
            names.append(filename)
            (Path(directory) / filename).write_bytes(content)
        try:
            return subprocess.run(
                [*command, *names], cwd=directory, capture_output=True, env=environment, check=False
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"Hadolint executable not found: {command[0]}") from exc


def _scan_batch(
    command: list[str], environment: dict[str, str], selected: set[str] | None,
    batch: list[tuple[bytes, list[str]]],
) -> list[tuple[str, str, str, int]]:
    result = _run_batch(command, environment, [content for content, _ in batch])
    first_path = batch[0][1][0]
    if result.returncode and b"Hadolint.Rule.DL3000" in result.stderr and b"Index too large" in result.stderr:
        # Hadolint 2.15.1 indexes past the end of short WORKDIR arguments.
        # Isolate the input, then spell its relative path with a ./ prefix so
        # Hadolint can report DL3000 and continue running its other rules.
        if len(batch) > 1:
            middle = len(batch) // 2
            return (
                _scan_batch(command, environment, selected, batch[:middle])
                + _scan_batch(command, environment, selected, batch[middle:])
            )
        content, paths = batch[0]
        corrected, replacements = _SHORT_WORKDIR.subn(
            lambda match: match[1] + b"./" + match[2].strip(b"\"'"),
            content,
        )
        if replacements:
            _logger.warning("Retrying %s path(s) with a WORKDIR spelling workaround at %s.", len(paths), first_path)
            result = _run_batch(command, environment, [corrected])
    if result.returncode:
        details = result.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Hadolint exited with status {result.returncode} in the batch starting at {first_path}: {details}")
    try:
        findings = json.loads(result.stdout)
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError(f"Hadolint returned invalid JSON in the batch starting at {first_path}") from exc
    if not isinstance(findings, list):
        raise RuntimeError(f"Hadolint returned invalid findings in the batch starting at {first_path}")
    names = {str(index): paths for index, (_, paths) in enumerate(batch)}
    counts: Counter[tuple[str, str, str]] = Counter()
    for finding in findings:
        if (
            not isinstance(finding, dict)
            or not isinstance(finding.get("code"), str)
            or not isinstance(finding.get("level"), str)
            or not isinstance(finding.get("file"), str)
            or finding["file"] not in names
        ):
            raise RuntimeError(f"Hadolint returned an invalid finding in the batch starting at {first_path}")
        rule = intern(finding["code"])
        if selected is None or rule in selected:
            severity = "ignore" if rule in _DEFAULT_IGNORED_RULES else intern(finding["level"])
            counts[finding["file"], severity, rule] += 1
    return [
        (path, severity, rule, count)
        for (filename, severity, rule), count in counts.items()
        for path in names[filename]
    ]


def scan_dockerfile_zip(
    archive_path: Path,
    rules_path: Path,
    *,
    hadolint: str = "hadolint",
    trusted_registries: tuple[str, ...] = (),
) -> DataFrame:
    """Run Hadolint on ZIP members and count findings by path, severity, and rule."""
    selected = _read_rule_report(rules_path)
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("HADOLINT_")}
    executable = which(hadolint)
    command = [str(Path(executable).resolve()) if executable else hadolint]
    workers = min(_MAX_WORKERS, os.cpu_count() or 1)
    rows = []
    scanned = 0
    dockerfiles = _group_dockerfiles(archive_path)
    if not dockerfiles:
        raise ValueError(f"No Dockerfiles found in {archive_path}")
    _logger.info(
        "Found %s Dockerfiles with %s unique contents.",
        f"{sum(map(len, dockerfiles.values())):,}", f"{len(dockerfiles):,}",
    )

    with TemporaryDirectory() as directory, ThreadPoolExecutor(max_workers=workers) as pool:
        config = Path(directory) / "hadolint.yaml"
        config.write_text("{}\n", encoding="utf-8")
        command.extend(("--config", str(config.resolve()), "--format", "json", "--no-fail", "--disable-ignore-pragma"))
        for registry in trusted_registries:
            command.extend(("--trusted-registry", registry))
        if selected is not None:
            for rule in sorted(_NATIVE_RULES - selected):
                command.extend(("--ignore", rule))
            for rule in sorted(selected & _DEFAULT_IGNORED_RULES):
                command.extend(("--info", rule))
        scan_batch = partial(_scan_batch, command, environment, selected)
        batches = _batches(iter(dockerfiles.items()))
        # Submit only as many batches as the workers can process at once.
        while group := list(islice(batches, workers)):
            for batch_rows in pool.map(scan_batch, group):
                rows.extend(batch_rows)
            completed = sum(len(paths) for batch in group for _, paths in batch)
            if (scanned + completed) // _PROGRESS_INTERVAL > scanned // _PROGRESS_INTERVAL:
                _logger.info("Scanned %s Dockerfiles so far.", f"{scanned + completed:,}")
            scanned += completed

    rows.sort()
    results = DataFrame(rows, columns=SCAN_COLUMNS)
    results.attrs["dockerfiles_scanned"] = scanned
    results.attrs["unique_dockerfiles_scanned"] = len(dockerfiles)
    return results


def write_scan_csv(results: DataFrame, output: Path) -> None:
    """Export the assignment's four CSV columns, even for an empty scan."""
    results.to_csv(output, columns=SCAN_COLUMNS, index=False, encoding="utf-8", lineterminator="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", type=Path, help="Task 2 element-name report")
    parser.add_argument("requirements", type=Path, help="Task 2 requirement report")
    parser.add_argument("dockerfiles", type=Path, help="ZIP archive of Dockerfiles")
    parser.add_argument("--output", type=Path, default=Path("outputs/scan"), help="Report directory")
    parser.add_argument("--hadolint", default="hadolint", help="Hadolint executable name or path")
    parser.add_argument("--trusted-registry", action="append", default=[], help="Registry allowed by DL3026; repeat as needed")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    outputs = (args.output / RULE_REPORT, args.output / SCAN_REPORT)
    try:
        reports = read_comparator_reports(args.names, args.requirements)
        inputs = {path.resolve() for path in (args.names, args.requirements, args.dockerfiles)}
        for output in outputs:
            if output.is_dir() or output.resolve() in inputs:
                raise ValueError(f"Cannot write report to {output}")
        args.output.mkdir(parents=True, exist_ok=True)

        with TemporaryDirectory(dir=args.output) as directory:
            staged_rules, staged_csv = (Path(directory) / output.name for output in outputs)
            write_rule_report(reports, staged_rules)
            results = scan_dockerfile_zip(
                args.dockerfiles, staged_rules, hadolint=args.hadolint,
                trusted_registries=tuple(args.trusted_registry),
            )
            write_scan_csv(results, staged_csv)
            staged_rules.replace(outputs[0])
            staged_csv.replace(outputs[1])
    except (BadZipFile, OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))

    print(f"Scanned {results.attrs['dockerfiles_scanned']:,} Dockerfiles.")
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
