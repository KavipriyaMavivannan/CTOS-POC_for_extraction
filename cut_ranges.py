import argparse
import json
from pathlib import Path

import fitz  # PyMuPDF
from llm_wrapper import extract_project_data

DEFAULT_PDF_PATH = r"C:\Users\e410032\Downloads\drive-download-20260130T060633Z-3-001\Sample Source Litigation\02.Gazettes\673600 - 05- 09- 2023.pdf"
DEFAULT_JSON_PATH = r"C:\Users\e410032\DAAiS\Training\new\Gazettes-POC\legal-automation-engine\CTOS_POC\classification.json"
DEFAULT_OUTDIR = r"C:\Users\e410032\DAAiS\Training\new\Gazettes-POC\legal-automation-engine\CTOS_POC\documents"
DEFAULT_LLM_OUT = r"C:\Users\e410032\DAAiS\Training\new\Gazettes-POC\legal-automation-engine\CTOS_POC\documents\llm_output.json"

def load_classification(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def split_ranges(data: dict):
    ranges = []
    if isinstance(data, dict) and "notices_found" in data:
        for item in data.get("notices_found", []):
            notice_type = str(item.get("notice_type", "")).strip() or "Unknown"
            start_page = int(item.get("start_page", 0))
            end_page = int(item.get("end_page", 0))
            if start_page and end_page and end_page >= start_page:
                ranges.append((notice_type, start_page, end_page))
    return ranges


def cut_pdf_ranges(pdf_path: Path, ranges, output_dir: Path):
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    outputs = []
    for idx, (notice_type, start_page, end_page) in enumerate(ranges, start=1):
        out = fitz.open()
        out.insert_pdf(doc, from_page=start_page - 1, to_page=end_page - 1)
        safe_type = "_".join(notice_type.split())
        type_dir = output_dir / safe_type
        type_dir.mkdir(parents=True, exist_ok=True)
        out_path = type_dir / f"{idx:03d}_{safe_type}_{start_page}_to_{end_page}.pdf"
        out.save(out_path)
        out.close()
        outputs.append(
            {
                "notice_type": notice_type,
                "start_page": start_page,
                "end_page": end_page,
                "path": out_path,
            }
        )
    doc.close()

    return outputs


def main():
    parser = argparse.ArgumentParser(description="Cut PDF ranges from classification JSON")
    parser.add_argument("pdf_path", nargs="?", default=DEFAULT_PDF_PATH, help="Path to PDF")
    parser.add_argument("classification_json", nargs="?", default=DEFAULT_JSON_PATH, help="Path to classification JSON")
    parser.add_argument("--outdir", default=DEFAULT_OUTDIR, help="Directory for split document PDFs")
    parser.add_argument("--llm-out", default=DEFAULT_LLM_OUT, help="Output JSON path for LLM results")
    parser.add_argument("--run-llm", action="store_true", default=True, help="Run LLM extraction on split PDFs")
    parser.add_argument("--no-llm", action="store_false", dest="run_llm", help="Disable LLM extraction")
    args = parser.parse_args()

    pdf_path = Path(args.pdf_path)
    json_path = Path(args.classification_json)
    if not pdf_path.exists():
        raise SystemExit(f"PDF not found: {pdf_path}")
    if not json_path.exists():
        raise SystemExit(f"JSON not found: {json_path}")

    data = load_classification(json_path)
    ranges = split_ranges(data)
    if not ranges:
        raise SystemExit("No ranges found in classification JSON")

    documents = cut_pdf_ranges(pdf_path, ranges, Path(args.outdir))
    print(f"Saved {len(documents)} document PDFs to {args.outdir}")

    if args.run_llm:
        responses = []
        for doc_info in documents:
            success, payload = extract_project_data(
                doc_info["notice_type"],
                [str(doc_info["path"])],
            )
            if success:
                responses.append(payload)
            else:
                responses.append(
                    {
                        "notice_type": doc_info["notice_type"],
                        "start_page": doc_info["start_page"],
                        "end_page": doc_info["end_page"],
                        "error": str(payload),
                    }
                )
        output = responses
        out_path = Path(args.llm_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Saved LLM output: {out_path}")


if __name__ == "__main__":
    main()
