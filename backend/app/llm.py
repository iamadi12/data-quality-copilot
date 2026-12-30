"""Small client for any OpenAI-compatible chat API. No key means the app runs without a model."""
import json
import os

import httpx


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.key = os.getenv("LLM_API_KEY", "")
        self.base = os.getenv("LLM_BASE_URL", "").rstrip("/")
        self.model = os.getenv("LLM_MODEL", "")
        self.transport = transport

    @property
    def ready(self) -> bool:
        return bool(self.key and self.base and self.model)

    def json(self, system: str, user: str) -> dict:
        try:
            with httpx.Client(transport=self.transport, timeout=40) as client:
                res = client.post(
                    f"{self.base}/chat/completions",
                    headers={"Authorization": f"Bearer {self.key}"},
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                    },
                )
                res.raise_for_status()
                text = res.json()["choices"][0]["message"]["content"]
            start, end = text.index("{"), text.rindex("}") + 1
            return json.loads(text[start:end])
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
            raise LLMError(f"{type(exc).__name__} from the model API") from exc
