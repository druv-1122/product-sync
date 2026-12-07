"""Optional second opinion for the lines the rules could not settle.

Deliberately limited:
  * off unless --llm is passed and credentials are in the environment
  * only product names, units and pack sizes leave the machine - no prices, stock or customer data
  * the answer is written to the report as a suggestion; it never changes the product file
  * a suggestion that names a key we did not offer is thrown away (guards against invented ids)
"""
import json
import logging
import os
import re
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

SYSTEM = ("You help reconcile grocery product names. Given a farmer's product line and a short list of "
          "catalogue products, say which catalogue product it refers to, or none. Be conservative: if a pack "
          "size is needed to decide and is not given, answer null. Reply with JSON only: "
          '{"key": "<one of the offered keys or null>", "confidence": 0.0-1.0, "reason": "<one short sentence>"}')


class LLMError(Exception):
    pass


def _post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise LLMError(f"HTTP {exc.code} from LLM API") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise LLMError(f"LLM request failed: {exc}") from exc


class LLMSuggester:
    def __init__(self, provider, model, api_key, timeout=30, transport=_post):
        if provider not in ("anthropic", "openai"):
            raise LLMError("LLM_PROVIDER must be 'anthropic' or 'openai'")
        self.provider, self.model, self.key = provider, model, api_key
        self.timeout, self._post = timeout, transport

    @classmethod
    def from_env(cls):
        provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
        model = os.environ.get("LLM_MODEL")
        key = os.environ.get("ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENAI_API_KEY")
        if not model or not key:
            raise LLMError("set LLM_MODEL and the provider's API key (ANTHROPIC_API_KEY / OPENAI_API_KEY) to use --llm")
        return cls(provider, model, key)

    def _ask(self, prompt):
        if self.provider == "anthropic":
            data = self._post("https://api.anthropic.com/v1/messages",
                              {"x-api-key": self.key, "anthropic-version": "2023-06-01",
                               "content-type": "application/json"},
                              {"model": self.model, "max_tokens": 300, "system": SYSTEM,
                               "messages": [{"role": "user", "content": prompt}]}, self.timeout)
            return "".join(b.get("text", "") for b in data.get("content", []))
        data = self._post("https://api.openai.com/v1/chat/completions",
                          {"Authorization": f"Bearer {self.key}", "content-type": "application/json"},
                          {"model": self.model, "response_format": {"type": "json_object"},
                           "messages": [{"role": "system", "content": SYSTEM},
                                        {"role": "user", "content": prompt}]}, self.timeout)
        return data["choices"][0]["message"]["content"]

    def suggest(self, line, candidates):
        """Returns a short human-readable string, or '' if there is nothing usable."""
        if not candidates:
            return ""
        offered = {c.row.key: c for c in candidates}
        lines = [f"- key {c.row.key}: {c.row.name}, pack {c.row.pack_label}" for c in offered.values()]
        prompt = (f"Farmer line: name={line.name!r}, category={line.category!r}, unit={line.unit_raw!r}\n"
                  f"Catalogue candidates:\n" + "\n".join(lines))
        try:
            text = self._ask(prompt)
            m = re.search(r"\{.*\}", text, re.S)
            data = json.loads(m.group(0)) if m else {}
        except (LLMError, KeyError, ValueError) as exc:
            log.warning("LLM suggestion failed for %r: %s", line.name, exc)
            return ""
        key = data.get("key")
        if key is not None and str(key) not in offered:
            log.warning("LLM named key %r that was not offered for %r; ignored", key, line.name)
            return ""
        reason = str(data.get("reason", ""))[:200]
        if key is None:
            return f"AI: none of the candidates, {reason}" if reason else ""
        return f"AI suggests {key} ({offered[str(key)].row.name}, {offered[str(key)].row.pack_label}); " \
               f"confidence {data.get('confidence', '?')}; {reason}"
