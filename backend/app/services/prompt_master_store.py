"""Prompt storage and automatic resolution from local JSON files.

Prompts are no longer stored in MongoDB. Each prompt is a JSON document in
``backend/app/prompts`` and uses the shared prompt data model. ``routing.json``
in the same folder holds the document-type to prompt mapping, so prompt
documents contain only prompt instructions and audit metadata.
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.services.document_type import document_type_category, infer_document_type

PROMPT_DIR = Path(__file__).resolve().parents[1] / "prompts"
ROUTING_FILE = PROMPT_DIR / "routing.json"
TEMPLATE_VARIABLE_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")

REQUIRED_VARIABLES = ("schema", "rawText", "fileName")
ROUTING_FILE_NAME = "routing.json"

# Business/config fields first, audit fields at the bottom.
_PROMPT_FIELD_ORDER = (
    "_id",
    "type",
    "tech",
    "name",
    "aiRole",
    "systemRole",
    "objective",
    "taskInstructions",
    "taskInput",
    "taskOutputFormat",
    "taskExample",
    "llm",
    "settingsJson",
    "version",
    "isDelete",
)
_PROMPT_AUDIT_FIELDS = ("createdBy", "createdAt", "updatedBy", "updatedAt")
_TEMPLATE_FIELDS = (
    "systemRole",
    "objective",
    "taskInstructions",
    "taskInput",
    "taskOutputFormat",
    "taskExample",
)


class PromptResolutionError(ValueError):
    """Raised when no usable prompt can be resolved for a document master."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def ordered_prompt_document(prompt: dict[str, Any]) -> dict[str, Any]:
    """Return a prompt document with audit fields placed at the bottom."""
    ordered: dict[str, Any] = {}
    reserved = set(_PROMPT_FIELD_ORDER) | set(_PROMPT_AUDIT_FIELDS)

    for key in _PROMPT_FIELD_ORDER:
        if key in prompt:
            ordered[key] = prompt[key]
    for key, value in prompt.items():
        if key not in reserved:
            ordered[key] = value
    for key in _PROMPT_AUDIT_FIELDS:
        if key in prompt:
            ordered[key] = prompt[key]
    return ordered


def _load_json(path: Path, *, label: str) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as exc:  # pragma: no cover - config errors are environmental
        raise PromptResolutionError(f"Could not read {label} '{path.name}': {exc}") from exc
    if not isinstance(payload, dict):
        raise PromptResolutionError(f"{label} '{path.name}' must contain a JSON object.")
    return payload


def _validate_prompt(prompt: dict[str, Any], source_name: str) -> None:
    if not str(prompt.get("_id") or "").strip():
        raise PromptResolutionError(f"Prompt '{source_name}' is missing _id.")
    if not str(prompt.get("name") or "").strip():
        raise PromptResolutionError(f"Prompt '{source_name}' is missing name.")
    if not isinstance(prompt.get("version"), int):
        raise PromptResolutionError(f"Prompt '{source_name}' version must be an integer.")
    if not str(prompt.get("systemRole") or "").strip():
        raise PromptResolutionError(f"Prompt '{source_name}' systemRole must not be empty.")

    settings = prompt.get("settingsJson")
    if not isinstance(settings, dict):
        raise PromptResolutionError(f"Prompt '{source_name}' settingsJson must be an object.")
    variables = settings.get("variables")
    if not isinstance(variables, list) or not all(isinstance(item, str) for item in variables):
        raise PromptResolutionError(
            f"Prompt '{source_name}' settingsJson.variables must be a list of strings."
        )
    missing = [name for name in REQUIRED_VARIABLES if name not in variables]
    if missing:
        raise PromptResolutionError(
            f"Prompt '{source_name}' is missing required variable(s): " + ", ".join(missing)
        )

    for field in _TEMPLATE_FIELDS:
        value = prompt.get(field)
        if not isinstance(value, str):
            continue
        unknown = [
            name for name in TEMPLATE_VARIABLE_RE.findall(value) if name not in variables
        ]
        if unknown:
            raise PromptResolutionError(
                f"Prompt '{source_name}' has undeclared variable(s) in {field}: "
                + ", ".join(sorted(set(unknown)))
            )


def load_prompts() -> list[dict[str, Any]]:
    """Load all active prompt documents from the local JSON folder."""
    if not PROMPT_DIR.is_dir():
        raise PromptResolutionError(f"Prompt folder not found: {PROMPT_DIR}")

    prompts: list[dict[str, Any]] = []
    for path in sorted(PROMPT_DIR.glob("*.json")):
        if path.name == ROUTING_FILE_NAME:
            continue
        payload = _load_json(path, label="prompt file")
        if payload.get("isDelete") is True:
            continue
        prompt = ordered_prompt_document(payload)
        _validate_prompt(prompt, path.name)
        prompts.append(prompt)

    if not prompts:
        raise PromptResolutionError(f"No active prompts found in {PROMPT_DIR}.")
    return prompts


def _routing() -> dict[str, Any]:
    if not ROUTING_FILE.is_file():
        raise PromptResolutionError(f"Prompt routing file not found: {ROUTING_FILE}")
    routing = _load_json(ROUTING_FILE, label="prompt routing file")
    return routing


def _find_prompt(prompts: list[dict[str, Any]], prompt_id: Any) -> dict[str, Any] | None:
    wanted = str(prompt_id)
    return next((prompt for prompt in prompts if str(prompt["_id"]) == wanted), None)


def _resolved(
    prompt: dict[str, Any], *, match_source: str, document_type: str
) -> dict[str, Any]:
    result = dict(prompt)
    result["_promptMatchSource"] = match_source
    result["_documentType"] = document_type
    return result


def _public(prompt: dict[str, Any]) -> dict[str, Any]:
    return {
        "promptId": str(prompt["_id"]),
        "type": prompt.get("type", "EXTRACTION"),
        "tech": prompt.get("tech", "field_extraction"),
        "name": prompt.get("name", ""),
        "version": int(prompt.get("version") or 0),
    }


def prompt_detail(prompt: dict[str, Any]) -> dict[str, Any]:
    detail: dict[str, Any] = {"promptId": str(prompt["_id"])}
    for key in _PROMPT_FIELD_ORDER[1:] + _PROMPT_AUDIT_FIELDS:
        if key in prompt:
            detail[key] = _jsonable(prompt[key])
    return detail


def prompt_match_summary(prompt: dict[str, Any] | None) -> dict[str, Any] | None:
    if prompt is None:
        return None
    return {
        **_public(prompt),
        "matchSource": prompt.get("_promptMatchSource", "unavailable"),
    }


def prompt_provenance(prompt: dict[str, Any] | None) -> dict[str, Any]:
    if prompt is None:
        return {}
    return {
        "promptId": str(prompt["_id"]),
        "promptVersion": int(prompt.get("version") or 0),
        "promptName": prompt.get("name", ""),
        "promptMatchSource": prompt.get("_promptMatchSource", "unavailable"),
        # The strict prompt model has no capabilities field.
        "promptCapabilities": [],
    }


def get_prompt(prompt_id: str | Any) -> dict[str, Any] | None:
    if prompt_id is None:
        return None
    return _find_prompt(load_prompts(), prompt_id)


def list_prompts(*, active_only: bool = True, latest_only: bool = False) -> list[dict[str, Any]]:
    """Return prompt details from JSON files.

    ``active_only`` is kept for API compatibility; local prompts are active
    unless ``isDelete`` is true.
    """
    prompts = sorted(
        load_prompts(),
        key=lambda item: (str(item.get("name") or ""), -int(item.get("version") or 0)),
    )
    if latest_only:
        latest: dict[str, dict[str, Any]] = {}
        for prompt in prompts:
            latest.setdefault(str(prompt.get("name") or ""), prompt)
        prompts = list(latest.values())
    return [prompt_detail(prompt) for prompt in prompts]


def resolve_for_master(master: dict[str, Any]) -> dict[str, Any]:
    """Pick a local JSON prompt for a document master."""
    prompts = load_prompts()
    routing = _routing()
    document_type = infer_document_type(master)
    category = document_type_category(document_type)

    explicit = master.get("promptId")
    if explicit:
        prompt = _find_prompt(prompts, explicit)
        if prompt is None:
            raise PromptResolutionError(
                "The document master's promptId points to a missing local JSON prompt."
            )
        return _resolved(prompt, match_source="masterOverride", document_type=document_type)

    prompt_id = (routing.get("documentTypePromptIds") or {}).get(document_type)
    match_source = "documentType"
    if not prompt_id:
        prompt_id = (routing.get("documentTypeCategoryPromptIds") or {}).get(category)
        match_source = "documentTypeCategory"
    if not prompt_id:
        prompt_id = routing.get("defaultPromptId")
        match_source = "default"
    if not prompt_id:
        raise PromptResolutionError(
            f"No local JSON prompt matches document type '{document_type}' and no default prompt is configured."
        )

    prompt = _find_prompt(prompts, prompt_id)
    if prompt is None:
        raise PromptResolutionError(
            f"Local JSON prompt '{prompt_id}' configured in routing.json was not found."
        )
    return _resolved(prompt, match_source=match_source, document_type=document_type)


def try_resolve_for_master(master: dict[str, Any]) -> dict[str, Any] | None:
    """Resolution used by read endpoints; a bad link must not break master listing."""
    try:
        return resolve_for_master(master)
    except Exception:
        return None
