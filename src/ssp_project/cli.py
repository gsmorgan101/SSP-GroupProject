"""Prepare benchmark PDFs or extract their key data elements with Gemma."""
import argparse
import json
from pathlib import Path
from .extractor import (validate_documents, build_zero_shot_prompt,
                        build_few_shot_prompt, build_chain_of_thought_prompt, extract_kdes)


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare CIS PDFs or extract KDEs with Gemma.")
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--extract", action="store_true", help="Run Gemma and write YAML and response logs")
    parser.add_argument("--recommendation", help="With --extract, process only the given CIS recommendation ID")
    args = parser.parse_args()
    if args.recommendation is not None and not args.extract:
        parser.error("--recommendation requires --extract")
    if args.extract:
        default_output = "outputs/extract-preview" if args.recommendation else "outputs/extract"
    else:
        default_output = "outputs/prepare"
    output = args.output or Path(default_output)
    try:
        documents = validate_documents(args.first, args.second)
        if args.extract:
            paths = extract_kdes(documents, output, recommendation=args.recommendation)
            for path in paths:
                print(path)
            print(output / "gemma-responses.txt")
            return
    except (ValueError, RuntimeError, OSError) as exc:
        parser.error(str(exc))
    output.mkdir(parents=True, exist_ok=True)
    summaries = []
    for index, doc in enumerate(documents, 1):
        # Prefixes prevent collisions for identical input filenames.
        prefix = f"{index}-{doc.path.stem}"
        (output / f"{prefix}.txt").write_text(doc.text, encoding="utf-8")
        first_page = next(page for page in doc.pages if page)
        previews = {
            "zero-shot": build_zero_shot_prompt(first_page),
            "few-shot": build_few_shot_prompt(first_page),
            "chain-of-thought": build_chain_of_thought_prompt(first_page),
        }
        (output / f"{prefix}-prompt-previews.json").write_text(
            json.dumps(previews, indent=2, ensure_ascii=False), encoding="utf-8")
        summaries.append({"file": doc.path.name, "pages": len(doc.pages), "characters": len(doc.text)})
    (output / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    print(json.dumps(summaries, indent=2))
    print(f"Preparation only: text and first-page prompt previews saved to {output}")


if __name__ == "__main__":
    main()
