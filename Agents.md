# Gazettes Flask API + UI (Newspaper Notices)

Goal
Build a single Flask app that accepts a Gazette PDF, classifies page ranges by project type, cuts each range into per-page PDFs, runs type-specific LLM extraction, and exports Excel in the provided format.

---

## 1) Project layout (keep in current folder)
Add/keep these files:
app.py
templates/index.html
static/style.css
static/app.js
uploads/ (runtime)
outputs/ (runtime)

Keep using:
llm_wrapper.py
prompts/
json_schema/

---

## 2) Dependencies
Install:
Flask
PyMuPDF (PDF render)
requests
python-dotenv
pandas
openpyxl

Example (PowerShell):
pip install flask pillow pymupdf requests python-dotenv pandas openpyxl

---

## 3) API behavior (Synchronous)

### POST /api/upload (synchronous)
Input: multipart form
file: PDF

Output (JSON):
{
  "job_id": "<uuid>",
  "zip_path": "/download/zip/<job_id>",
  "annotated_png_url": "/static/outputs/<job_id>/preview.png",
  "json_path": "/download/json/<job_id>",
  "excel_path": "/download/excel/<job_id>"
}

Flow (single request/response, no background jobs):
1) Save upload to uploads/<job_id>/.
2) Run LLM classification to find page ranges per project type.
3) Cut page ranges into per-page PDFs under outputs/<job_id>/cut_images/<RangeFolder>/page_<n>.pdf.
4) For each range and project type (Bankruptcy, Winding Up, Summon):
   - Load its prompt file.
   - Send the range page PDFs to LLM.
5) Combine responses into output.json.
6) Convert LLM output into Excel using the provided column format.
7) Create ZIP: outputs/<job_id>/result.zip containing output.json, classification.json, output.xlsx.
8) Return URLs for UI.

### GET /download/zip/<job_id>
Return outputs/<job_id>/result.zip

### GET /download/json/<job_id>
Return outputs/<job_id>/output.json

### GET /download/excel/<job_id>
Return outputs/<job_id>/output.xlsx

---

## 4) UI requirements (templates/index.html)
Layout (responsive split based on screen size):
Left panel: upload + input preview
Right panel: JSON view + Preview tab
Top-right buttons: Download Excel + Download ZIP

Behavior:
White background theme.
JSON and preview tab panels use light orange background.
Split layout adapts to user resolution (stack panels on smaller screens).
Show spinner/loader while processing.

---

## 5) LLM prompts (prompts/)
Required prompt files:
- prompts/classify_ranges.system.txt
- prompts/classify_ranges.user.txt
- prompts/bankruptcy.system.txt
- prompts/bankruptcy.user.txt
- prompts/winding_up.system.txt
- prompts/winding_up.user.txt
- prompts/summon.system.txt
- prompts/summon.user.txt

Required JSON Schemas:
- json_schema/classify_ranges.schema.json
- json_schema/bankruptcy.schema.json
- json_schema/winding_up.schema.json
- json_schema/summon.schema.json

### Classification output JSON format (required)
{
  "notices_found": [
    {
      "notice_type": "Bankruptcy | Summon | Winding Up",
      "start_page": 1,
      "end_page": 3
    }
  ]
}

---

## 6) Excel format
Each project type writes to its own Excel sheet using camelCase keys.

Bankruptcy columns:
- caseNumber
- debtorName
- icNumber
- newIcNumber
- otherIdentification
- courtType
- courtLocation
- plaintiff
- lawFirm
- address
- amountRm
- noticeDate
- petitionDate
- hearingDate
- orderDate
- dischargeRatePercent
- solicitor
- solicitorReference
- officialAssigneeReference
- officialAssigneeLocation
- lastDayOfReceivingProofs
- creditorFirstMeeting
- creditorsGeneralMeeting

Winding Up columns:
- caseNumber
- companyName
- lcNumber
- newLcNumber
- courtType
- courtLocation
- companyAddress
- petitioner
- petitionerIndex
- petitionerDate
- hearingDate
- orderDate
- amountRm
- officialAssigneeReference
- officialAssigneeLocation
- solicitor
- solicitorReference
- liquidator
- lastDayReceivingProofs
- creditorFirstMeeting
- creditorsGeneralMeeting

Summon columns:
- caseNumber
- defendantName
- icNumber
- newIcNumber
- otherIdentification
- courtType
- courtLocation
- plaintiff
- plaintiffIndex
- firm
- address
- amountRm
- hearingDate
- actionDate
- solicitorReference
- solicitor

---

## 7) Error handling
If LLM fails, return HTTP 400 with error text + job_id.
If PDF rendering fails (missing PyMuPDF), return error.
Always return a job_id for tracing.

---

## 8) Acceptance checklist
Upload PDF from UI.
Page ranges classified per project type.
Range page PDFs created per range.
LLM extraction per project type.
Excel downloads with correct columns.
JSON displayed correctly.
ZIP includes output.json, classification.json, output.xlsx.
