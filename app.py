from flask import Flask, request, jsonify, send_file, render_template
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
import os
import uuid
import json
import logging
import zipfile
import shutil
from typing import Dict, List, Tuple

load_dotenv()

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
UPLOAD_ROOT = os.path.join(APP_ROOT, "uploads")
OUTPUT_ROOT = os.path.join(APP_ROOT, "outputs")
STATIC_OUTPUT_ROOT = os.path.join(APP_ROOT, "static", "outputs")

os.makedirs(UPLOAD_ROOT, exist_ok=True)
os.makedirs(OUTPUT_ROOT, exist_ok=True)
os.makedirs(STATIC_OUTPUT_ROOT, exist_ok=True)

app = Flask(__name__)

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
logger = logging.getLogger("gazettes")

ALLOWED_EXTENSIONS = {".pdf"}
PROJECT_TYPES = ["Bankruptcy", "Winding Up", "Summon"]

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

try:
    import pandas as pd
except Exception:
    pd = None

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None


try:
    from llm_wrapper import classify_page_ranges, extract_project_data
except Exception as exc:
    classify_page_ranges = None
    extract_project_data = None
    logger.warning("llm_wrapper.py not available: %s", exc)


def allowed_file(filename: str) -> bool:
    _, ext = os.path.splitext(filename.lower())
    return ext in ALLOWED_EXTENSIONS


def is_pdf(path: str) -> bool:
    return os.path.splitext(path.lower())[1] == ".pdf"


def save_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def parse_page_ranges(data: Dict) -> Dict[str, List[Tuple[int, int]]]:
    """
    Accepted JSON formats (flexible):
    1) Current:
       {"notices_found": [{"notice_type": "Bankruptcy", "start_page": 1, "end_page": 3}]}
    2) Legacy:
       {"projects": [{"type": "Bankruptcy", "start_page": 1, "end_page": 3}]}
    3) Legacy:
       {"ranges": {"Bankruptcy": [{"start": 1, "end": 3}]}}
    4) Legacy:
       {"data": {"Bankruptcy": [{"start_page": "1", "end_page": "3"}]}}
    """
    ranges: Dict[str, List[Tuple[int, int]]] = {t: [] for t in PROJECT_TYPES}
    type_aliases = {
        "winding up": "Winding Up",
        "winding_up": "Winding Up",
        "windingup": "Winding Up",
        "bankruptcy": "Bankruptcy",
        "summon": "Summon",
    }

    if not data:
        return ranges

    if isinstance(data, dict) and "notices_found" in data and isinstance(data["notices_found"], list):
        for item in data["notices_found"]:
            if not isinstance(item, dict):
                continue
            ptype = str(item.get("notice_type", "")).strip()
            normalized = type_aliases.get(ptype.lower(), ptype)
            if normalized not in ranges:
                continue
            start = int(item.get("start_page", item.get("start", 0)))
            end = int(item.get("end_page", item.get("end", 0)))
            if start and end:
                ranges[normalized].append((start, end))
        return ranges

    if isinstance(data, dict) and "data" in data and isinstance(data["data"], dict):
        for ptype, items in data["data"].items():
            normalized = type_aliases.get(str(ptype).strip().lower(), str(ptype).strip())
            if normalized not in ranges or not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                start = int(item.get("start_page", item.get("start", 0)))
                end = int(item.get("end_page", item.get("end", 0)))
                if start and end:
                    ranges[normalized].append((start, end))
        return ranges

    if isinstance(data, dict) and "projects" in data and isinstance(data["projects"], list):
        for item in data["projects"]:
            ptype = str(item.get("type", "")).strip()
            normalized = type_aliases.get(ptype.lower(), ptype)
            if normalized in ranges:
                start = int(item.get("start_page", item.get("start", 0)))
                end = int(item.get("end_page", item.get("end", 0)))
                if start and end:
                    ranges[normalized].append((start, end))
        return ranges

    if isinstance(data, dict) and "ranges" in data and isinstance(data["ranges"], dict):
        for ptype, items in data["ranges"].items():
            normalized = type_aliases.get(str(ptype).strip().lower(), str(ptype).strip())
            if normalized not in ranges:
                continue
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    start = int(item.get("start", item.get("start_page", 0)))
                    end = int(item.get("end", item.get("end_page", 0)))
                    if start and end:
                        ranges[normalized].append((start, end))
        return ranges

    return ranges


def render_pdf_page(pdf_path: str, page_index: int, output_path: str, dpi: int = 144) -> None:
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to render PDF pages")
    doc = fitz.open(pdf_path)
    page = doc[page_index]
    pix = page.get_pixmap(dpi=dpi)
    pix.save(output_path)
    doc.close()


def flatten_ranges(ranges: Dict[str, List[Tuple[int, int]]]) -> List[Tuple[str, int, int]]:
    flattened: List[Tuple[str, int, int]] = []
    for notice_type, items in ranges.items():
        for start, end in items:
            flattened.append((notice_type, start, end))
    return flattened


def save_range_page_pdfs(pdf_path: str, ranges: List[Tuple[str, int, int]], output_dir: str) -> Dict[Tuple[str, int, int], List[str]]:
    if fitz is None:
        raise RuntimeError("PyMuPDF is required to split PDFs")
    os.makedirs(output_dir, exist_ok=True)
    doc = fitz.open(pdf_path)
    all_pages: Dict[Tuple[str, int, int], List[str]] = {}
    for idx, (notice_type, start_page, end_page) in enumerate(ranges, start=1):
        safe_type = "_".join(notice_type.split())
        range_dir = os.path.join(output_dir, f"{idx:03d}_{safe_type}_{start_page}_to_{end_page}")
        os.makedirs(range_dir, exist_ok=True)
        page_paths: List[str] = []
        for page_num in range(start_page, end_page + 1):
            out = fitz.open()
            out.insert_pdf(doc, from_page=page_num - 1, to_page=page_num - 1)
            page_path = os.path.join(range_dir, f"page_{page_num}.pdf")
            out.save(page_path)
            out.close()
            page_paths.append(page_path)
        all_pages[(notice_type, start_page, end_page)] = page_paths
    doc.close()
    return all_pages


def normalize_records(data) -> List[Dict]:
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        if "items" in data and isinstance(data["items"], list):
            return [d for d in data["items"] if isinstance(d, dict)]
        return [data]
    return []


def records_to_excel_for_type(notice_type: str, records: List[Dict], output_path: str) -> None:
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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/upload", methods=["POST"])
def upload():
    if "file" not in request.files:
        return jsonify({"error": "Missing file field"}), 400

    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    if not allowed_file(file.filename):
        return jsonify({"error": "Unsupported file type"}), 400

    job_id = str(uuid.uuid4())
    upload_dir = os.path.join(UPLOAD_ROOT, job_id)
    output_dir = os.path.join(OUTPUT_ROOT, job_id)
    static_output_dir = os.path.join(STATIC_OUTPUT_ROOT, job_id)

    os.makedirs(upload_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(static_output_dir, exist_ok=True)

    filename = secure_filename(file.filename)
    input_path = os.path.join(upload_dir, filename)
    file.save(input_path)

    logger.info("Uploaded file saved: %s", input_path)

    if classify_page_ranges is None or extract_project_data is None:
        return jsonify({"job_id": job_id, "error": "llm_wrapper.py not available"}), 400

    classification_success = False
    classification_result = None

    if is_pdf(input_path):
        if fitz is None:
            return jsonify({"job_id": job_id, "error": "PyMuPDF required for PDF classification"}), 400
        classification_success, classification_result = classify_page_ranges(input_path)
    else:
        return jsonify({"job_id": job_id, "error": "Only PDF input is supported in this workflow"}), 400

    if not classification_success:
        logger.error("Classification failed: %s", classification_result)
        return jsonify({"job_id": job_id, "error": str(classification_result)}), 400

    classification_json_path = os.path.join(output_dir, "classification.json")
    save_json(classification_json_path, classification_result)

    ranges = parse_page_ranges(classification_result)
    flattened = flatten_ranges(ranges)
    cuts_dir = os.path.join(output_dir, "cut_images")
    pages_by_range = save_range_page_pdfs(input_path, flattened, cuts_dir)

    project_outputs = {}
    records_by_type: Dict[str, List[Dict]] = {t: [] for t in PROJECT_TYPES}
    for (notice_type, start_page, end_page), page_paths in pages_by_range.items():
        if notice_type not in PROJECT_TYPES:
            continue
        success, project_data = extract_project_data(notice_type, page_paths)
        key = f"{notice_type}_{start_page}_to_{end_page}"
        if not success:
            logger.error("Extraction failed for %s: %s", notice_type, project_data)
            project_outputs[key] = {"error": str(project_data)}
            continue

        project_outputs[key] = project_data
        records_by_type[notice_type].extend(normalize_records(project_data))

    output_json = {
        "classification": classification_result,
        "projects": project_outputs,
    }
    output_json_path = os.path.join(output_dir, "output.json")
    save_json(output_json_path, output_json)

    excel_dir = os.path.join(output_dir, "excel")
    os.makedirs(excel_dir, exist_ok=True)
    excel_paths = []
    for notice_type, records in records_by_type.items():
        if not records:
            continue
        safe_name = notice_type.replace(" ", "_")
        excel_path = os.path.join(excel_dir, f"{safe_name}.xlsx")
        records_to_excel_for_type(notice_type, records, excel_path)
        excel_paths.append(excel_path)

    preview_path = None
    if is_pdf(input_path) and fitz is not None:
        preview_path = os.path.join(output_dir, "preview.png")
        render_pdf_page(input_path, 0, preview_path)

    if preview_path and os.path.exists(preview_path):
        shutil.copy2(preview_path, os.path.join(static_output_dir, "preview.png"))

    zip_path = os.path.join(output_dir, "result.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(output_json_path, arcname="output.json")
        zf.write(classification_json_path, arcname="classification.json")
        for excel_path in excel_paths:
            if os.path.exists(excel_path):
                zf.write(excel_path, arcname=os.path.join("excel", os.path.basename(excel_path)))
        for root, _, files in os.walk(cuts_dir):
            for name in files:
                if name.lower().endswith(".pdf"):
                    full_path = os.path.join(root, name)
                    rel_path = os.path.relpath(full_path, output_dir)
                    zf.write(full_path, arcname=rel_path)

    logger.info("Zip created: %s", zip_path)

    return jsonify({
        "job_id": job_id,
        "zip_path": f"/download/zip/{job_id}",
        "annotated_png_url": f"/static/outputs/{job_id}/preview.png",
        "json_path": f"/download/json/{job_id}",
        "excel_path": f"/download/excel/{job_id}",
    })


@app.route("/download/zip/<job_id>")
def download_zip(job_id):
    path = os.path.join(OUTPUT_ROOT, job_id, "result.zip")
    if not os.path.exists(path):
        return jsonify({"error": "Not found"}), 404
    return send_file(path, as_attachment=True, download_name="result.zip")


@app.route("/download/json/<job_id>")
def download_json(job_id):
    path = os.path.join(OUTPUT_ROOT, job_id, "output.json")
    if not os.path.exists(path):
        return jsonify({"error": "Not found"}), 404
    return send_file(path, as_attachment=True, download_name="output.json")


@app.route("/download/excel/<job_id>")
def download_excel(job_id):
    excel_dir = os.path.join(OUTPUT_ROOT, job_id, "excel")
    if not os.path.isdir(excel_dir):
        return jsonify({"error": "Not found"}), 404
    zip_path = os.path.join(OUTPUT_ROOT, job_id, "excel.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in os.listdir(excel_dir):
            if name.lower().endswith(".xlsx"):
                zf.write(os.path.join(excel_dir, name), arcname=name)
    return send_file(zip_path, as_attachment=True, download_name="excel.zip")


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
