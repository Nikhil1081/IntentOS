"""LLM access through any OpenAI-compatible endpoint: Groq, Ollama or a custom one."""

from __future__ import annotations

import ipaddress
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from backend.config import DEFAULT_SETTINGS
from backend.database.db import Database
from backend.secrets_store import SecretStore, redact
from backend.tools.base import ToolError

log = logging.getLogger(__name__)


class ProviderError(ToolError):
    pass


def is_local_url(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass
class Provider:
    name: str
    base_url: str
    model: str
    api_key: str | None
    whisper_model: str = ""

    @property
    def local(self) -> bool:
        return is_local_url(self.base_url)

    @property
    def label(self) -> str:
        return f"{self.model} ({'on this computer' if self.local else self.name})"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _fail(self, e: Exception) -> ProviderError:
        if isinstance(e, httpx.HTTPStatusError):
            code = e.response.status_code
            try:
                e.response.read()
                detail = e.response.json().get("error", {})
                detail = detail.get("message", "") if isinstance(detail, dict) else str(detail)
            except Exception:
                detail = ""
            message = {401: "rejected the API key", 403: "refused access", 404: f"does not offer the model {self.model}",
                       429: "is rate-limiting requests"}.get(code, f"returned error {code}")
            return ProviderError(redact(f"{self.name} {message}.{' ' + detail[:200] if detail else ''}"), transient=code == 429 or code >= 500)
        return ProviderError(f"{self.name} could not be reached at {urlsplit(self.base_url).netloc}.", transient=True)

    def _body(self, system: str, user: str, **extra) -> dict:
        return {"model": self.model, "temperature": 0.1,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], **extra}

    def complete_json(self, messages: list[dict]) -> dict:
        body = {"model": self.model, "temperature": 0, "messages": messages, "response_format": {"type": "json_object"}}
        try:
            r = httpx.post(f"{self.base_url.rstrip('/')}/chat/completions", json=body, headers=self._headers(), timeout=90)
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"] or ""
        except httpx.HTTPError as e:
            raise self._fail(e) from None
        except (KeyError, IndexError, ValueError) as e:
            raise ProviderError(f"{self.name} returned an unreadable response.") from e
        match = re.search(r"\{.*\}", text, re.S)
        try:
            value = json.loads(match.group(0) if match else text)
        except ValueError as e:
            raise ProviderError("The model did not return valid JSON.", transient=True) from e
        if not isinstance(value, dict):
            raise ProviderError("The model did not return a JSON object.", transient=True)
        return value

    def stream(self, system: str, user: str) -> Iterator[str]:
        try:
            with httpx.stream("POST", f"{self.base_url.rstrip('/')}/chat/completions", headers=self._headers(),
                              json=self._body(system, user, stream=True), timeout=120) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line.startswith("data:") or line.strip() == "data: [DONE]":
                        continue
                    try:
                        choices = json.loads(line[5:])["choices"]
                    except (ValueError, KeyError):
                        continue
                    if choices and (text := choices[0].get("delta", {}).get("content")):
                        yield text
        except httpx.HTTPError as e:
            raise self._fail(e) from None

    def transcribe(self, audio: bytes, filename: str, mime: str) -> str:
        if not self.whisper_model:
            raise ProviderError("Voice input needs Groq. Choose it in AI settings.")
        try:
            r = httpx.post(f"{self.base_url.rstrip('/')}/audio/transcriptions", headers=self._headers(), timeout=60,
                           files={"file": (filename, audio, mime)}, data={"model": self.whisper_model, "response_format": "json"})
            r.raise_for_status()
            return str(r.json().get("text", "")).strip()
        except httpx.HTTPError as e:
            raise self._fail(e) from None

    def models(self) -> list[str]:
        try:
            r = httpx.get(f"{self.base_url.rstrip('/')}/models", headers=self._headers(), timeout=15)
            r.raise_for_status()
            return sorted(m["id"] for m in r.json().get("data", []))
        except httpx.HTTPError as e:
            raise self._fail(e) from None


def load_provider(db: Database, secrets: SecretStore) -> Provider | None:
    def s(key: str):
        return db.get_setting(key, DEFAULT_SETTINGS[key])

    name = s("provider")
    if name == "groq":
        key = secrets.get("groq_api_key")
        return Provider("Groq", s("groq_base_url"), s("groq_model"), key, s("whisper_model")) if key else None
    if name == "ollama":
        return Provider("Ollama", s("ollama_base_url"), s("ollama_model"), None)
    if name == "custom" and s("custom_base_url") and s("custom_model"):
        return Provider("Custom provider", s("custom_base_url"), s("custom_model"), secrets.get("custom_api_key"))
    return None
