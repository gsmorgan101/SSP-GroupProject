"""Extract, compare, and scan from two CIS PDFs and a Dockerfile ZIP."""

import argparse
import logging
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, is_zipfile

from .comparator import (
    ELEMENT_NAME_REPORT,
    REQUIREMENT_REPORT,
    load_kde_pair,
    write_element_name_differences,
    write_requirement_differences,
)
from .executor import (
    RULE_REPORT,
    SCAN_REPORT,
    read_comparator_reports,
    scan_dockerfile_zip,
    write_rule_report,
    write_scan_csv,
)
from .extractor import extract_kdes, validate_documents


_logger = logging.getLogger(__name__)


def run_pipeline(
    first: Path,
    second: Path,
    dockerfiles: Path,
    output: Path,
    *,
    hadolint: str = "hadolint",
    trusted_registries: tuple[str, ...] = (),
) -> tuple[Path, ...]:
    """Run all three stages and publish the reports after the scan succeeds."""
    if not is_zipfile(dockerfiles):
        raise ValueError(f"Expected a Dockerfile ZIP archive: {dockerfiles}")
    executable = which(hadolint)
    if executable is None:
        raise ValueError(f"Hadolint executable not found: {hadolint}")
    documents = validate_documents(first, second)
    kde_names = tuple(f"{index}-{doc.path.stem}-kdes.yaml" for index, doc in enumerate(documents, 1))
    names = (*kde_names, "gemma-responses.txt", ELEMENT_NAME_REPORT, REQUIREMENT_REPORT, RULE_REPORT, SCAN_REPORT)
    destinations = tuple(output / name for name in names)
    inputs = {first.resolve(), second.resolve(), dockerfiles.resolve()}
    for path in destinations:
        if path.is_dir() or path.resolve() in inputs:
            raise ValueError(f"Cannot write pipeline artifact to {path}")

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        _logger.info("Extracting KDEs with Gemma.")
        yaml_paths = extract_kdes(documents, staging)

        _logger.info("Comparing extracted requirements.")
        baseline, revised = load_kde_pair(*yaml_paths)
        element_report = staging / ELEMENT_NAME_REPORT
        requirement_report = staging / REQUIREMENT_REPORT
        write_element_name_differences(baseline, revised, element_report)
        write_requirement_differences(baseline, revised, requirement_report)

        reports = read_comparator_reports(element_report, requirement_report)
        rules = staging / RULE_REPORT
        write_rule_report(reports, rules)
        _logger.info("Scanning Dockerfiles with Hadolint.")
        findings = scan_dockerfile_zip(
            dockerfiles, rules, hadolint=str(Path(executable).resolve()),
            trusted_registries=trusted_registries,
        )
        write_scan_csv(findings, staging / SCAN_REPORT)
        for path in destinations:
            (staging / path.name).replace(path)
    _logger.info("Scanned %s Dockerfiles.", f"{findings.attrs['dockerfiles_scanned']:,}")
    return destinations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="First CIS benchmark PDF")
    parser.add_argument("second", type=Path, help="Second CIS benchmark PDF")
    parser.add_argument("dockerfiles", type=Path, help="ZIP archive of Dockerfiles")
    parser.add_argument("--output", type=Path, default=Path("outputs/pipeline"), help="Report directory")
    parser.add_argument("--hadolint", default="hadolint", help="Hadolint executable name or path")
    parser.add_argument("--trusted-registry", action="append", default=[], help="Registry allowed by DL3026; repeat as needed")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        artifacts = run_pipeline(
            args.first, args.second, args.dockerfiles, args.output, hadolint=args.hadolint,
            trusted_registries=tuple(args.trusted_registry),
        )
    except (BadZipFile, ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))

    for artifact in artifacts:
        print(artifact)


if __name__ == "__main__":
    main()
