"""Compare two YAML files produced by the KDE extractor."""

import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml


NO_ELEMENT_NAME_DIFFERENCES = "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
NO_REQUIREMENT_DIFFERENCES = "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"
ELEMENT_NAME_REPORT = "element-name-differences.txt"
REQUIREMENT_REPORT = "requirement-differences.txt"

RequirementsByElement = dict[str, set[str]]


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise yaml.constructor.ConstructorError(
                None, None, "Duplicate YAML mapping key", node.start_mark
            )
        return mapping


def _single_line(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value.splitlines()) == 1


def _load_kde_file(path: str | Path) -> RequirementsByElement:
    source = Path(path)
    try:
        with source.open(encoding="utf-8") as stream:
            elements = yaml.load(stream, Loader=_UniqueKeyLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Could not read KDE YAML {source}: {exc}") from exc

    if not isinstance(elements, dict):
        raise ValueError(f"{source}: expected a YAML mapping of KDEs")

    requirements_by_element: RequirementsByElement = {}
    for key, element in elements.items():
        if not _single_line(key) or not isinstance(element, dict) or set(element) != {"name", "requirements"}:
            raise ValueError(f"{source}: element {key!r} must contain name and requirements")

        name = element["name"]
        requirements = element["requirements"]
        if not _single_line(name):
            raise ValueError(f"{source}: element {key!r} needs a nonempty, single-line name")
        if not isinstance(requirements, list) or any(not _single_line(item) for item in requirements):
            raise ValueError(f"{source}: element {key!r} needs a list of single-line requirement strings")

        name = name.strip()
        if name in requirements_by_element:
            raise ValueError(f"{source}: duplicate element name {name!r}")
        requirements_by_element[name] = {item.strip() for item in requirements}
    return requirements_by_element


def load_kde_pair(first: str | Path, second: str | Path) -> tuple[RequirementsByElement, RequirementsByElement]:
    """Read both files, indexing each element by its name."""
    return _load_kde_file(first), _load_kde_file(second)


def write_element_name_differences(
    first: RequirementsByElement, second: RequirementsByElement, output: Path
) -> None:
    """Report element names present in exactly one of the two inputs."""
    differences = sorted(first.keys() ^ second.keys())
    lines = differences or [NO_ELEMENT_NAME_DIFFERENCES]
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_requirement_differences(
    first: RequirementsByElement, second: RequirementsByElement, output: Path
) -> None:
    """Report each changed element and requirement pair as a CSV record."""
    differences = []
    for name in sorted(first.keys() | second.keys()):
        changed = first.get(name, set()) ^ second.get(name, set())
        differences.extend((name, requirement) for requirement in sorted(changed))

    with output.open("w", encoding="utf-8", newline="") as stream:
        if differences:
            csv.writer(stream, lineterminator="\n").writerows(differences)
        else:
            stream.write(NO_REQUIREMENT_DIFFERENCES + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="First KDE YAML file")
    parser.add_argument("second", type=Path, help="Second KDE YAML file")
    parser.add_argument("--output", type=Path, default=Path("outputs/compare"), help="Report directory")
    args = parser.parse_args()

    reports = (args.output / ELEMENT_NAME_REPORT, args.output / REQUIREMENT_REPORT)
    try:
        first, second = load_kde_pair(args.first, args.second)
        inputs = {args.first.resolve(), args.second.resolve()}
        args.output.mkdir(parents=True, exist_ok=True)
        for report in reports:
            if report.is_dir():
                raise ValueError(f"Report path is a directory: {report}")
            if report.resolve() in inputs:
                raise ValueError(f"Report path overlaps a KDE YAML input: {report}")

        # Prepare both reports before replacing the files from a previous comparison.
        with TemporaryDirectory(dir=args.output) as directory:
            staged_names, staged_requirements = (Path(directory) / report.name for report in reports)
            write_element_name_differences(first, second, staged_names)
            write_requirement_differences(first, second, staged_requirements)
            staged_names.replace(reports[0])
            staged_requirements.replace(reports[1])
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    for report in reports:
        print(report)


if __name__ == "__main__":
    main()
