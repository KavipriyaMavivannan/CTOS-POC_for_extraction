import argparse
import json
from pathlib import Path

from llm_wrapper import extract_project_data

try:
    import pandas as pd
except Exception:
    pd = None

DEFAULT_CLASSIFICATION = r"C:\Users\e410032\Repository\ctos\CTOS POC\Gazettes-POC\legal-automation-engine\CTOS_POC\classification.json"
DEFAULT_DOCDIR = r"C:\Users\e410032\Repository\ctos\CTOS POC\Gazettes-POC\legal-automation-engine\CTOS_POC\documents"
DEFAULT_OUT = str(Path.cwd() / "llm_output.json")
DEFAULT_EXCEL_OUT = str(Path.cwd() / "llm_output.xlsx")
DEFAULT_EXCEL_DIR = str(Path.cwd() / "notice_excels")

EXCEL_COLUMNS = {
    "Bankruptcy": [
        "caseNumber",
        "debtorName",
        "icNumber",
        "newIcNumber",
        "otherIdentification",
        "courtType",
        "courtLocation",
        "plaintiff",
        "lawFirm",
        "address",
        "amountRm",
        "noticeDate",
        "petitionDate",
        "hearingDate",
        "orderDate",
        "dischargeRatePercent",
        "solicitor",
        "solicitorReference",
        "officialAssigneeReference",
        "officialAssigneeLocation",
        "lastDayOfReceivingProofs",
        "creditorFirstMeeting",
        "creditorsGeneralMeeting",
    ],
    "Winding Up": [
        "caseNumber",
        "companyName",
        "lcNumber",
        "newLcNumber",
        "courtType",
        "courtLocation",
        "companyAddress",
        "petitioner",
        "petitionerIndex",
        "petitionerDate",
        "hearingDate",
        "orderDate",
        "amountRm",
        "officialAssigneeReference",
        "officialAssigneeLocation",
        "solicitor",
        "solicitorReference",
        "liquidator",
        "lastDayReceivingProofs",
        "creditorFirstMeeting",
        "creditorsGeneralMeeting",
    ],
    "Summon": [
        "caseNumber",
        "defendantName",
        "icNumber",
        "newIcNumber",
        "otherIdentification",
        "courtType",
        "courtLocation",
        "plaintiff",
        "plaintiffIndex",
        "firm",
        "address",
        "amountRm",
        "hearingDate",
        "actionDate",
        "solicitorReference",
        "solicitor",
    ],
}

TYPE_ALIASES = {
    "winding up": "Winding Up",
    "winding_up": "Winding Up",
    "windingup": "Winding Up",
    "bankruptcy": "Bankruptcy",
    "summon": "Summon",
}


def normalize_type(value: str) -> str:
    name = str(value or "").strip()
    return TYPE_ALIASES.get(name.lower(), name)


def load_classification(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def extract_ranges(data: dict):
    ranges = []
    if isinstance(data, dict) and "notices_found" in data:
        for item in data.get("notices_found", []):
            if not isinstance(item, dict):
                continue
            notice_type = normalize_type(item.get("notice_type", ""))
            start_page = int(item.get("start_page", 0))
            end_page = int(item.get("end_page", 0))
            if notice_type and start_page and end_page and end_page >= start_page:
                ranges.append((notice_type, start_page, end_page))
    return ranges


def find_range_pdf(docdir: Path, notice_type: str, start_page: int, end_page: int) -> Path | None:
    safe_type = "_".join((notice_type or "").split()) or "Unknown"
    type_dir = docdir / safe_type
    pattern = f"*_{safe_type}_{start_page}_to_{end_page}.pdf"
    candidates = []
    if type_dir.exists():
        candidates = sorted(type_dir.glob(pattern))
    if not candidates:
        candidates = sorted(docdir.glob(f"**/{pattern}"))
    return candidates[0] if candidates else None


def normalize_records(data) -> list[dict]:
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        if "items" in data and isinstance(data["items"], list):
            return [d for d in data["items"] if isinstance(d, dict)]
        return [data]
    return []


def records_to_excel(records_by_type: dict, output_path: str) -> None:
    if pd is None:
        raise RuntimeError("pandas is required to generate Excel output")
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for notice_type, records in records_by_type.items():
            columns = EXCEL_COLUMNS.get(notice_type, [])
            rows = []
            for record in records:
                row = {col: record.get(col) for col in columns}
                rows.append(row)
            df = pd.DataFrame(rows, columns=columns)
            sheet_name = notice_type.replace(" ", "_")
            df.to_excel(writer, sheet_name=sheet_name, index=False)


def records_to_excel_for_type(notice_type: str, records: list[dict], output_path: str) -> None:
    if pd is None:
        raise RuntimeError("pandas is required to generate Excel output")
    columns = EXCEL_COLUMNS.get(notice_type, [])
    rows = []
    for record in records:
        row = {col: record.get(col) for col in columns}
        rows.append(row)
    df = pd.DataFrame(rows, columns=columns)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        sheet_name = notice_type.replace(" ", "_")
        df.to_excel(writer, sheet_name=sheet_name, index=False)


def main():
    parser = argparse.ArgumentParser(
        description="Use classification.json + split notice PDFs to extract notice data via LLM."
    )
    parser.add_argument("--classification", default=DEFAULT_CLASSIFICATION, help="Path to classification.json")
    parser.add_argument("--docdir", default=DEFAULT_DOCDIR, help="Directory containing split notice PDFs")
    parser.add_argument( "--out", default=DEFAULT_OUT, help="Output JSON manifest path. Per-PDF JSON files are written to a sibling directory with the same name as the output file.")
    parser.add_argument("--excel-out", default=DEFAULT_EXCEL_OUT, help="Output Excel path")
    parser.add_argument("--excel-dir", default=DEFAULT_EXCEL_DIR, help="Directory for per-notice Excel files")
    args = parser.parse_args()

    classification_path = Path(args.classification)
    if not classification_path.exists():
        raise SystemExit(f"Classification JSON not found: {classification_path}")

    docdir = Path(args.docdir)
    if not docdir.exists():
        raise SystemExit(f"Split documents directory not found: {docdir}")

    data = load_classification(classification_path)
    ranges = extract_ranges(data)
    if not ranges:
        raise SystemExit("No ranges found in classification JSON")

    responses = []
    records_by_type = {}
    excel_dir = Path(args.excel_dir)
    excel_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out)
    out_dir = out_path.parent / out_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    for notice_type, start_page, end_page in ranges:
        pdf_path = find_range_pdf(docdir, notice_type, start_page, end_page)
        if pdf_path is None:
            responses.append(
                {
                    "notice_type": notice_type,
                    "start_page": start_page,
                    "end_page": end_page,
                    "error": f"Split PDF not found under {docdir}",
                }
            )
            continue

        success, payload = extract_project_data(
            notice_type,
            [str(pdf_path)],
        )
        safe_type = notice_type.replace(" ", "_")
        out_name = f"{safe_type}_{start_page}_to_{end_page}_{pdf_path.stem}.json"
        per_pdf_out = out_dir / out_name
        if success:
            responses.append(
                {
                    "notice_type": notice_type,
                    "start_page": start_page,
                    "end_page": end_page,
                    "pdf": str(pdf_path),
                    "output": str(per_pdf_out),
                    "status": "ok",
                }
            )
            per_pdf_out.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            records_by_type.setdefault(notice_type, []).extend(normalize_records(payload))
            output_type = payload.get("noticeType") if isinstance(payload, dict) else notice_type
            safe_out_type = str(output_type or notice_type).strip() or notice_type
            safe_name = safe_out_type.replace(" ", "_")
            type_excel_path = excel_dir / f"{safe_name}.xlsx"
            records_to_excel_for_type(
                notice_type, records_by_type.get(notice_type, []), str(type_excel_path)
            )
            if any(records_by_type.values()):
                records_to_excel(records_by_type, args.excel_out)
        else:
            responses.append(
                {
                    "notice_type": notice_type,
                    "start_page": start_page,
                    "end_page": end_page,
                    "pdf": str(pdf_path),
                    "output": str(per_pdf_out),
                    "status": "error",
                    "error": str(payload),
                }
            )
    out_path.write_text(json.dumps(responses, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved: {out_path}")

    if any(records_by_type.values()):
        records_to_excel(records_by_type, args.excel_out)
        print(f"Saved Excel: {args.excel_out}")


if __name__ == "__main__":
    main()
