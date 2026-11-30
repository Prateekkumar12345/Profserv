"""Azure OpenAI / Foundry extraction of values for a document master's fields.

The master definition is the contract: the model may only return field codes that
actually exist in the active master. ``gpt-oss-120b`` is a Responses API model, so
that API is tried first (both via the deployment URL and the Foundry v1 base URL),
with classic Chat Completions as a last resort for other deployments.

The master sends only field identity, datatype and unit metadata: the AI extracts
reported values and the report's own reference interval as verbatim text, but
never judges a result against it.

Unlike the early prototype, a failure is returned with ``succeeded=False`` and the
actual error message so the processing pipeline can fail loudly instead of quietly
falling back to deterministic matching.
"""

import json
import logging
import re
from typing import Any

from app.core.config import Settings
from app.services.document_hints import build_hint_section
from app.services.models import LlmExtractionResult, LlmFieldValue
from app.services.prompt_master_store import resolve_for_master
from app.services.reference_range import extract_reference_interval
from app.utils.text_utils import truncate

logger = logging.getLogger(__name__)


def _field_schema(master: dict[str, Any]) -> list[dict[str, Any]]:
    """Reduce a master document to the schema sent to the model."""
    schema: list[dict[str, Any]] = []
    for definition in master.get("fields", []):
        code = definition.get("fieldCode")
        if not code:
            continue
        unit = definition.get("unit") or {}
        unit_is_object = isinstance(unit, dict)
        schema.append(
            {
                "fieldCode": code,
                "fieldName": definition.get("fieldName") or code,
                "dataType": definition.get("dataType") or "STRING",
                "recognizedNames": definition.get("recognizedNames")
                or definition.get("aliases")
                or [],
                "unit": unit.get("standardUnit") if unit_is_object else unit,
                "acceptedUnits": unit.get("acceptedUnits", []) if unit_is_object else [],
            }
        )
    return schema


def _content_text(value: Any) -> str:
    """Normalize string, list-of-blocks or dict message content into plain text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict):
                inner = item.get("text") or item.get("content")
                if inner:
                    parts.append(_content_text(inner))
            elif item:
                parts.append(str(item))
        return "".join(parts)
    return str(value or "")


def _extract_fields(payload: Any) -> list[Any] | None:
    """Accept the documented shape plus a few common model variations."""
    if isinstance(payload, list):
        return payload if all(isinstance(item, dict) for item in payload) else None
    if not isinstance(payload, dict):
        return None

    fields = payload.get("fields")
    if isinstance(fields, list):
        return fields
    if isinstance(fields, dict):
        return [
            {"fieldCode": code, **(value if isinstance(value, dict) else {"value": value})}
            for code, value in fields.items()
        ]
    if "fieldCode" in payload:
        return [payload]
    if isinstance(payload.get("data"), (dict, list)):
        return _extract_fields(payload["data"])
    return None


def _parse_json(content: Any) -> dict[str, Any]:
    """Parse a JSON object from model output, tolerating fences and prose."""
    cleaned = _content_text(content).strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.IGNORECASE | re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()

    candidates = [cleaned]
    # Scan for balanced JSON objects so reasoning-model wrappers and trailing
    # prose do not break parsing.
    for start, char in enumerate(cleaned):
        if char != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for end in range(start, len(cleaned)):
            token = cleaned[end]
            if in_string:
                if escaped:
                    escaped = False
                elif token == "\\":
                    escaped = True
                elif token == '"':
                    in_string = False
                continue
            if token == '"':
                in_string = True
            elif token == "{":
                depth += 1
            elif token == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(cleaned[start : end + 1])
                    break

    errors: list[str] = []
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
            continue
        fields = _extract_fields(payload)
        if fields is not None:
            return {"fields": fields}
        errors.append("no 'fields' array found")
    raise ValueError("Could not parse field JSON: " + "; ".join(errors[:3]))


class LlmFieldExtractor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: Any | None = None
        self._v1_client: Any | None = None

    @property
    def enabled(self) -> bool:
        return (
            self.settings.AI_FIELD_EXTRACTION_ENABLED
            and self.settings.ai_field_extraction_configured
        )

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import AzureOpenAI

            self._client = AzureOpenAI(
                api_key=self.settings.AZURE_OPENAI_KEY,
                azure_endpoint=self.settings.AZURE_OPENAI_ENDPOINT,
                api_version=self.settings.AZURE_OPENAI_API_VERSION,
                timeout=self.settings.AI_FIELD_EXTRACTION_TIMEOUT_SECONDS,
                max_retries=1,
            )
        return self._client

    def _get_v1_client(self) -> Any:
        """Foundry v1 endpoint: model selection is in the body, not the path."""
        if self._v1_client is None:
            from openai import OpenAI

            base_url = self.settings.AZURE_OPENAI_ENDPOINT.rstrip("/") + "/openai/v1"
            self._v1_client = OpenAI(
                api_key=self.settings.AZURE_OPENAI_KEY,
                base_url=base_url,
                timeout=self.settings.AI_FIELD_EXTRACTION_TIMEOUT_SECONDS,
                max_retries=1,
            )
        return self._v1_client

    @staticmethod
    def _llm_settings(prompt: dict[str, Any] | None) -> dict[str, Any]:
        llm = (prompt or {}).get("llm")
        return llm if isinstance(llm, dict) else {}

    @staticmethod
    def _render(template: Any, values: dict[str, Any]) -> str:
        text = str(template or "")
        unresolved = re.findall(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}", text)
        unknown = [name for name in unresolved if name not in values]
        if unknown:
            raise ValueError("Unresolved prompt variable(s): " + ", ".join(sorted(set(unknown))))

        def replace(match: re.Match[str]) -> str:
            return values[match.group(1)]

        return re.sub(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}", replace, text)

    def _build_prompt(
        self,
        *,
        raw_text: str,
        schema: list[dict[str, Any]],
        filename: str | None,
        prompt: dict[str, Any] | None = None,
        hints: str | None = None,
    ) -> tuple[str, bool]:
        prompt_definition = prompt or {}
        llm_settings = self._llm_settings(prompt_definition)
        try:
            max_chars = int(llm_settings.get("maxChars") or self.settings.AI_FIELD_EXTRACTION_MAX_CHARS)
        except (TypeError, ValueError):
            max_chars = self.settings.AI_FIELD_EXTRACTION_MAX_CHARS
        truncated = len(raw_text) > max_chars
        excerpt = raw_text[:max_chars] + ("\n[...text truncated...]" if truncated else "")

        values = {
            "fileName": str(filename or "document"),
            "schema": json.dumps(schema, ensure_ascii=False, indent=2),
            "rawText": excerpt,
            "hints": hints or "No document-specific heading hints configured.",
        }

        rendered_system = self._render(prompt_definition.get("systemRole"), values).strip()
        if not rendered_system:
            raise ValueError("Prompt systemRole is empty.")
        prompt_definition["_renderedSystemRole"] = rendered_system

        parts: list[str] = []
        for field in (
            "objective",
            "taskInstructions",
            "taskInput",
            "taskOutputFormat",
            "taskExample",
        ):
            rendered = self._render(prompt_definition.get(field), values).strip()
            if rendered:
                parts.append(rendered)

        assembled = "\n\n".join(parts)
        if hints and "{{hints}}" not in assembled:
            assembled = assembled.rstrip() + "\n\n" + hints
        if not assembled.strip():
            raise ValueError("Prompt has no user instructions configured.")
        return assembled, truncated

    @staticmethod
    def _system_prompt(prompt: dict[str, Any] | None) -> str:
        prompt_definition = prompt or {}
        rendered = str(
            prompt_definition.get("_renderedSystemRole")
            or prompt_definition.get("systemRole")
            or ""
        ).strip()
        if not rendered:
            raise ValueError("Prompt systemRole is empty.")
        return rendered

    def _deployment(self, prompt: dict[str, Any] | None) -> str:
        llm_settings = self._llm_settings(prompt)
        return str(llm_settings.get("deployment") or self.settings.AZURE_OPENAI_DEPLOYMENT)

    def _max_output_tokens(self, prompt: dict[str, Any] | None) -> int:
        llm_settings = self._llm_settings(prompt)
        try:
            return int(llm_settings.get("maxOutputTokens") or self.settings.AI_FIELD_EXTRACTION_MAX_OUTPUT_TOKENS)
        except (TypeError, ValueError):
            return self.settings.AI_FIELD_EXTRACTION_MAX_OUTPUT_TOKENS

    def _request_via_responses(
        self, client: Any, prompt: str, *, prompt_definition: dict[str, Any] | None
    ) -> tuple[str, str | None]:
        response = client.responses.create(
            model=self._deployment(prompt_definition),
            instructions=self._system_prompt(prompt_definition),
            input=prompt,
            max_output_tokens=self._max_output_tokens(prompt_definition),
        )
        text = _content_text(getattr(response, "output_text", ""))
        if not text.strip():
            raise ValueError("The model returned an empty response.")
        return text, getattr(response, "model", None)

    def _request_via_chat(
        self, client: Any, prompt: str, *, prompt_definition: dict[str, Any] | None
    ) -> tuple[str, str | None]:
        completion = client.chat.completions.create(
            model=self._deployment(prompt_definition),
            messages=[
                {"role": "system", "content": self._system_prompt(prompt_definition)},
                {"role": "user", "content": prompt},
            ],
            max_completion_tokens=self._max_output_tokens(prompt_definition),
        )
        text = _content_text(completion.choices[0].message.content)
        if not text.strip():
            raise ValueError("The model returned an empty chat completion.")
        return text, getattr(completion, "model", None)

    def _to_result(
        self,
        payload: dict[str, Any],
        schema: list[dict[str, Any]],
        *,
        model: str | None,
        truncated: bool,
    ) -> LlmExtractionResult:
        allowed = {item["fieldCode"] for item in schema}
        result = LlmExtractionResult(model=model, truncated=truncated, succeeded=True)

        best: dict[str, LlmFieldValue] = {}
        for item in payload["fields"]:
            if not isinstance(item, dict):
                continue
            code = str(item.get("fieldCode") or "").strip()
            if code not in allowed:
                if len(result.warnings) < 5:
                    result.warnings.append(f"Ignored unknown field code: {code[:60]}")
                continue

            value = item.get("value")
            if value == "":
                value = None

            confidence: float | None = None
            if item.get("confidence") is not None:
                try:
                    confidence = max(0.0, min(1.0, float(item["confidence"])))
                except (TypeError, ValueError):
                    confidence = None

            interval_payload = item.get("referenceInterval")
            if interval_payload is None:
                # Legacy model output is converted to one verbatim text value
                # during rollout; it is never stored as numeric min/max fields.
                interval_payload = (
                    item.get("referenceIntervals")
                    or item.get("referenceRange")
                    or item.get("normalReferenceRange")
                    or item.get("referenceRangeText")
                )
                if interval_payload is None and (
                    item.get("referenceRangeMin") is not None
                    or item.get("referenceRangeMax") is not None
                ):
                    interval_payload = {
                        "min": item.get("referenceRangeMin"),
                        "max": item.get("referenceRangeMax"),
                        "displayText": item.get("referenceRangeText"),
                    }

            candidate = LlmFieldValue(
                fieldCode=code,
                value=value,
                unit=str(item["unit"]) if item.get("unit") else None,
                sourceText=truncate(str(item.get("sourceText") or ""), 300) or None,
                confidence=confidence,
                referenceInterval=extract_reference_interval(interval_payload),
            )
            previous = best.get(code)
            if previous is None or (confidence or 0) > (previous.confidence or 0):
                best[code] = candidate

        result.fields = list(best.values())
        return result

    def extract(
        self,
        *,
        raw_text: str,
        master: dict[str, Any],
        filename: str | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> LlmExtractionResult:
        """Return master-aligned field values, with an explicit failure result.

        ``prompt`` is normally supplied by the processing service so provenance
        can be recorded before the call. Callers that do not supply one (for
        example the repair script) are resolved here from the document master.
        """
        try:
            prompt_definition = prompt or resolve_for_master(master)
        except Exception as exc:
            return LlmExtractionResult(
                succeeded=False, warnings=[f"Prompt resolution failed: {exc}"]
            )

        def failed(message: str) -> LlmExtractionResult:
            result = LlmExtractionResult(succeeded=False, warnings=[truncate(message, 800)])
            self._attach_prompt(result, prompt_definition)
            return result

        if not self.enabled:
            return failed("AI field extraction is not configured; check AZURE_OPENAI_* in .env.")

        schema = _field_schema(master)
        if not schema:
            return failed("Document master has no configured fields.")
        if not raw_text or not raw_text.strip():
            return failed("No extracted text was available for AI extraction.")

        hint_section = build_hint_section(master.get("additionalExtractionHints"))
        try:
            assembled_prompt, truncated = self._build_prompt(
                raw_text=raw_text,
                schema=schema,
                filename=filename,
                prompt=prompt_definition,
                hints=hint_section,
            )
        except ValueError as exc:
            return failed(str(exc))

        attempts: list[str] = []
        text: str | None = None
        model: str | None = None

        # 1) gpt-oss-120b is served by the Responses API.
        try:
            text, model = self._request_via_responses(
                self._get_client(), assembled_prompt, prompt_definition=prompt_definition
            )
        except Exception as exc:
            attempts.append(f"Responses API: {type(exc).__name__}: {exc}")

        # 2) Foundry v1 base URL (model selected in the request body).
        if text is None:
            try:
                text, model = self._request_via_responses(
                    self._get_v1_client(), assembled_prompt, prompt_definition=prompt_definition
                )
            except Exception as exc:
                attempts.append(f"Foundry v1 Responses API: {type(exc).__name__}: {exc}")

        # 3) Classic Chat Completions for other deployments.
        if text is None:
            try:
                text, model = self._request_via_chat(
                    self._get_client(), assembled_prompt, prompt_definition=prompt_definition
                )
            except Exception as exc:
                attempts.append(f"Chat Completions: {type(exc).__name__}: {exc}")

        if text is None:
            detail = " | ".join(attempts)
            logger.warning("AI field extraction request failed: %s", detail)
            return failed(detail)

        try:
            result = self._to_result(
                _parse_json(text),
                schema,
                model=model or self._deployment(prompt_definition),
                truncated=truncated,
            )
        except Exception as exc:
            detail = (
                f"{type(exc).__name__}: {exc}; response preview: {truncate(text, 200)}"
            )
            logger.warning("AI field extraction parse failed: %s", detail)
            return failed(detail)

        self._attach_prompt(result, prompt_definition)
        if truncated:
            result.warnings.append(
                f"Document text was truncated to "
                f"{self._llm_settings(prompt_definition).get('maxChars') or self.settings.AI_FIELD_EXTRACTION_MAX_CHARS} characters."
            )
        logger.info(
            "AI field extraction returned %s value(s) with prompt '%s' v%s for %s",
            len(result.fields),
            prompt_definition.get("name"),
            prompt_definition.get("version"),
            filename or "document",
        )
        return result

    @staticmethod
    def _attach_prompt(result: LlmExtractionResult, prompt: dict[str, Any]) -> None:
        from app.services.prompt_master_store import prompt_provenance

        provenance = prompt_provenance(prompt)
        result.promptId = provenance.get("promptId")
        result.promptVersion = provenance.get("promptVersion")
        result.promptName = provenance.get("promptName")
        result.promptMatchSource = provenance.get("promptMatchSource")
        result.promptCapabilities = provenance.get("promptCapabilities", [])
