import base64
import json
import mimetypes
import os
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

SCHEMA_PATHS = {
    "Bankruptcy": BASE_DIR / "json_schema" / "bankruptcy.schema.json",
    "Winding Up": BASE_DIR / "json_schema" / "winding_up.schema.json",
    "Summon": BASE_DIR / "json_schema" / "summon.schema.json",
}

PROJECT_PROMPTS = {
    "Bankruptcy": (BASE_DIR / "prompts" / "bankruptcy.system.txt", BASE_DIR / "prompts" / "bankruptcy.user.txt"),
    "Winding Up": (BASE_DIR / "prompts" / "winding_up.system.txt", BASE_DIR / "prompts" / "winding_up.user.txt"),
    "Summon": (BASE_DIR / "prompts" / "summon.system.txt", BASE_DIR / "prompts" / "summon.user.txt"),
}

CLASSIFY_PROMPTS = (
    BASE_DIR / "prompts" / "classify_ranges.system.txt",
    BASE_DIR / "prompts" / "classify_ranges.user.txt",
)
CLASSIFY_SCHEMA_PATH = BASE_DIR / "json_schema" / "classify_ranges.schema.json"


def load_prompt(prompt_path: Optional[str]) -> str:
    path = Path(prompt_path)
    return path.read_text(encoding="utf-8")


def load_schema(schema_path: Optional[Path]) -> dict:
    if not schema_path or not schema_path.exists():
        return {}
    return json.loads(schema_path.read_text(encoding="utf-8-sig"))


def _sanitize_schema(schema: dict) -> dict:
    if not isinstance(schema, dict):
        return {}
    props = schema.get("properties")
    required = schema.get("required")
    if isinstance(props, dict) and isinstance(required, list):
        schema["required"] = [r for r in required if r in props]
        for key, value in props.items():
            if isinstance(value, dict):
                props[key] = _sanitize_schema(value)
    items = schema.get("items")
    if isinstance(items, dict):
        schema["items"] = _sanitize_schema(items)
    return schema


def encode_file_to_base64(path: str) -> str:
    data = Path(path).read_bytes()
    return base64.b64encode(data).decode("utf-8")


def guess_mime_type(path: str) -> str:
    mime, _ = mimetypes.guess_type(path)
    return mime or "application/octet-stream"


def _build_request(system_prompt: str, user_prompt: str, file_paths, response_schema: dict) -> dict:
    parts = [{"text": user_prompt}]
    for file_path in file_paths:
        parts.append({
            "inline_data": {
                "mime_type": guess_mime_type(file_path),
                "data": encode_file_to_base64(file_path)
            }
        })

    temperature = os.getenv("temperature")
    max_tokens = os.getenv("max_token")
    gen_config = {}
    if temperature is not None:
        try:
            gen_config["temperature"] = float(temperature)
        except Exception:
            pass
    if max_tokens is not None:
        try:
            value = int(max_tokens)
            if value > 0:
                gen_config["maxOutputTokens"] = value
        except Exception:
            pass
    if response_schema:
        gen_config["response_schema"] = _sanitize_schema(response_schema)

    return {
        "contents": [
            {
                "role": "user",
                "parts": parts,
            }
        ],
        "generationConfig": gen_config,
        "system_instruction": {"parts": [{"text": system_prompt}]},
    }


def _post_to_llm(request_body: dict) -> tuple:
    try:
        model =  "gemini-3-pro-preview"
        api_key = os.getenv("api_key")
        if not model or not api_key:
            return False, "model or api_key not set"

        url = f"https://llmfoundry.straive.com/gemini/v1beta/models/{model}:generateContent"
        headers = {"Authorization": f"Bearer {api_key}:Classification_Extraction"}

        resp = requests.post(url, headers=headers, json=request_body, timeout=300)
        if not resp.ok:
            return False, f"HTTP {resp.status_code}: {resp.text}"
        payload = resp.json()

        candidate = payload.get("candidates", [{}])[0]
        finish_reason = (candidate.get("finishReason") or "").strip().upper()
        if finish_reason and finish_reason != "STOP":
            raise RuntimeError(f"Gemini stopped with reason {finish_reason}: {payload}")

        text = (
            candidate.get("content", {}).get("parts", [{}])[0].get("text", "")
            .strip()
            .strip("```json")
            .strip()
        )
        return True, json.loads(text) if text else {}
    except Exception as e:
        return False, e


def classify_page_ranges(file_path: str):
    system_path, user_path = CLASSIFY_PROMPTS
    if not system_path.exists() or not user_path.exists():
        return False, f"Missing classification prompts: {system_path}, {user_path}"

    system_prompt = load_prompt(str(system_path))
    user_prompt = load_prompt(str(user_path))
    schema = load_schema(CLASSIFY_SCHEMA_PATH)
    request_body = _build_request(system_prompt, user_prompt, [file_path], response_schema=schema)
    return _post_to_llm(request_body)


def extract_project_data(project_type: str, image_paths):
    prompt_paths = PROJECT_PROMPTS.get(project_type)
    if not prompt_paths:
        return False, f"Missing prompt configuration for {project_type}"

    system_path, user_path = prompt_paths
    if not system_path.exists() or not user_path.exists():
        return False, f"Missing prompt files for {project_type}: {system_path}, {user_path}"

    system_prompt = load_prompt(str(system_path))
    user_prompt = load_prompt(str(user_path))
    schema = load_schema(SCHEMA_PATHS.get(project_type))

    request_body = _build_request(system_prompt, user_prompt, image_paths, response_schema=schema)
    return _post_to_llm(request_body)
