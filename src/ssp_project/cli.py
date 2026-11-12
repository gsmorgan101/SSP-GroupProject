"""Preparation command; does not run Gemma or claim to extract KDEs."""
import argparse
import json
from pathlib import Path
from .extractor import (validate_documents, build_zero_shot_prompt,
                        build_few_shot_prompt, build_chain_of_thought_prompt)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate PDFs and export text/prompt previews (no LLM inference).")
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--output", type=Path, default=Path("outputs/prepare"))
    args = parser.parse_args()
    try:
        documents = validate_documents(args.first, args.second)
    except ValueError as exc:
        parser.error(str(exc))
    args.output.mkdir(parents=True, exist_ok=True)
    summaries = []
    for index, doc in enumerate(documents, 1):
        # Prefixes prevent collisions for identical input filenames.
        prefix = f"{index}-{doc.path.stem}"
        (args.output / f"{prefix}.txt").write_text(doc.text, encoding="utf-8")
        first_page = next(page for page in doc.pages if page)
        previews = {
            "zero-shot": build_zero_shot_prompt(first_page),
            "few-shot": build_few_shot_prompt(first_page),
            "chain-of-thought": build_chain_of_thought_prompt(first_page),
        }
        (args.output / f"{prefix}-prompt-previews.json").write_text(
            json.dumps(previews, indent=2, ensure_ascii=False), encoding="utf-8")
        summaries.append({"file": doc.path.name, "pages": len(doc.pages), "characters": len(doc.text)})
    (args.output / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    print(json.dumps(summaries, indent=2))
    print(f"Preparation only: text and first-page prompt previews saved to {args.output}")


if __name__ == "__main__":
    main()
