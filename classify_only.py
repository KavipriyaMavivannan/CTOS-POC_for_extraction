import argparse
import json
from pathlib import Path

from llm_wrapper import classify_page_ranges

DEFAULT_INPUT_PATH = r"C:\Users\e410032\Downloads\drive-download-20260130T060633Z-3-001\Sample Source Litigation\02.Gazettes\673600 - 05- 09- 2023.pdf"
DEFAULT_OUTPUT_PATH = r"C:\Users\e410032\DAAiS\Training\new\Gazettes-POC\legal-automation-engine\CTOS_POC\classification.json"


def main():
    parser = argparse.ArgumentParser(description="Classify Gazette page ranges")
    parser.add_argument("pdf_path", nargs="?", default=DEFAULT_INPUT_PATH, help="Path to PDF or image")
    parser.add_argument("--out", default=DEFAULT_OUTPUT_PATH, help="Output JSON path")
    args = parser.parse_args()

    input_path = Path(args.pdf_path)
    if not input_path.exists():
        raise SystemExit(f"File not found: {input_path}")

    success, result = classify_page_ranges(str(input_path))
    if not success:
        raise SystemExit(f"Classification failed: {result}")

    out_path = Path(args.out)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()
