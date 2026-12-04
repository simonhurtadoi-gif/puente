"""
The single place where Puente calls a model.

Every call asks for JSON that follows a schema, is cached on disk by a hash of its
input, and is logged. An invalid answer is retried once; after that call_json
returns None and the caller must treat the case as unresolved.
"""

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "output" / "llm_cache"
LOG_FILE = ROOT / "output" / "llm_log.jsonl"

# Model names live here and nowhere else.
MAPPING_MODEL = "claude-opus-5-5"   # stronger model: understands what each column means
MATCHING_MODEL = "claude-haiku-5-5"  # fast, cheap model: ambiguous person matches

# Models that can hand a refused request over to another model on the server.
MODELS_WITH_FALLBACK = {MAPPING_MODEL}

MAX_ATTEMPTS = 2
MAX_TOKENS = 16000

calls = 0  # times a model answer was asked for in this process, cached or not


def cache_key(request):
    """Hash everything that can change the answer."""
    text = json.dumps(request, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def log_call(**entry):
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    entry = {"time": datetime.now().isoformat(timespec="seconds"), **entry}
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def send(client, request):
    """Make one API call and return the raw response."""
    params = {
        "model": request["model"],
        "max_tokens": MAX_TOKENS,
        "system": request["system"],
        "messages": [{"role": "user", "content": request["prompt"]}],
        "output_config": {
            "effort": request["effort"],
            "format": {"type": "json_schema", "schema": request["schema"]},
        },
    }
    if request["model"] in MODELS_WITH_FALLBACK:
        return client.beta.messages.create(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
        )
    return client.messages.create(**params)


def parse_answer(response, validate):
    """Turn a response into checked data. Raise ValueError if it cannot be trusted."""
    if response.stop_reason != "end_turn":
        raise ValueError(f"model stopped early: {response.stop_reason}")
    text = "".join(block.text for block in response.content if block.type == "text")
    data = json.loads(text)  # a JSON error is also a ValueError
    validate(data)
    return data


def call_json(task, model, system, prompt, schema, validate, effort="medium", client=None):
    """
    Ask a model for JSON.

    validate(data) must raise ValueError when the data is wrong.
    Returns the data, or None if no valid answer came back after MAX_ATTEMPTS.
    API errors (bad key, no credit, no network) are not caught: they should be seen.
    """
    global calls
    calls += 1
    request = {"model": model, "system": system, "prompt": prompt,
               "schema": schema, "effort": effort}
    key = cache_key(request)
    cache_file = CACHE_DIR / f"{key}.json"

    if cache_file.exists():
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        validate(data)
        log_call(task=task, model=model, key=key[:12], result="cache hit")
        return data

    if client is None:
        load_dotenv(ROOT / ".env")
        client = anthropic.Anthropic()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        started = time.monotonic()
        response = send(client, request)
        usage = {"served_by": response.model,
                 "seconds": round(time.monotonic() - started, 1),
                 "input_tokens": response.usage.input_tokens,
                 "output_tokens": response.usage.output_tokens}
        try:
            data = parse_answer(response, validate)
        except ValueError as error:
            log_call(task=task, model=model, key=key[:12], attempt=attempt,
                     result=f"invalid: {error}", **usage)
            continue
        log_call(task=task, model=model, key=key[:12], attempt=attempt, result="ok", **usage)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data

    return None
