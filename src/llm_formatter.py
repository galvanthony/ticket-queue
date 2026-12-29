"""
LLM formatting module for the Higher Ed & IT Vertical Meme Network.

Backends:
- queue: Pop next unused pre-batched meme from data/queues/<account_id>.json (PRIMARY).
- gemini: Google Gemini API (GEMINI_API_KEY, free tier fallback).
- openrouter: OpenRouter Chat Completions API (OPENROUTER_API_KEY fallback).
- together: Together.ai Chat Completions API (TOGETHER_API_KEY fallback).
- opencode: OpenCode Zen / local OpenAI-compatible endpoint.
  PRIVACY NOTE: Free OpenCode Zen models may log prompts for training.
  Never pass credentials or sensitive data.
- auto: Try queue -> gemini -> openrouter -> together -> opencode -> mock.
- mock: Deterministic offline meme generator for local rendering tests.

Enforces strict JSON output:
{
  "hook": "1-sentence POV setup",
  "punchline": "Short sharp follow-up / caption",
  "bg_video_tag": "server_room | office_chaos | tired_desk",
  "slack_shareability_score": 8
}
"""

import json
import os
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import requests
from loguru import logger

from data_fetcher import select_featured_pain_point


VALID_BG_TAGS = ("server_room", "office_chaos", "tired_desk")
REPO_ROOT = Path(__file__).resolve().parent.parent
QUEUES_DIR = REPO_ROOT / "data" / "queues"
HISTORY_DIR = REPO_ROOT / "data" / "history"

MOCK_MEMES: Dict[str, list] = {
    "tier1_edtech": [
        {
            "hook": "Vendor demo: 'Our LTI 1.3 integration takes five minutes to set up.'",
            "punchline": "Day 14: three SSO loops, a blank iframe, and a support doc from 2019.",
            "bg_video_tag": "server_room",
            "slack_shareability_score": 9,
        },
        {
            "hook": "POV: It's 11:52 PM during finals week and the LMS status page turns yellow.",
            "punchline": "I am about to experience 400 emails with the exact same subject line.",
            "bg_video_tag": "server_room",
            "slack_shareability_score": 10,
        },
    ],
    "tier2_highered": [
        {
            "hook": "Someone just hit Reply All on a 4,000-person campus email to say 'please remove me.'",
            "punchline": "Sixteen more people are now replying all to explain how Reply All works.",
            "bg_video_tag": "office_chaos",
            "slack_shareability_score": 9,
        },
        {
            "hook": "Just got invited to a 60-minute pre-meeting to plan the agenda for the governance committee.",
            "punchline": "Deliverable: scheduling the follow-up meeting.",
            "bg_video_tag": "office_chaos",
            "slack_shareability_score": 8,
        },
    ],
    "tier3_it": [
        {
            "hook": "User: 'I already restarted my laptop three times before opening this ticket.'",
            "punchline": "Task Manager uptime: 47 days, 14 hours, 22 minutes.",
            "bg_video_tag": "tired_desk",
            "slack_shareability_score": 10,
        },
        {
            "hook": "We spent six months rolling out mandatory MFA to kill weak passwords.",
            "punchline": "Just saw the Finance team's PIN on a neon sticky note under the monitor.",
            "bg_video_tag": "tired_desk",
            "slack_shareability_score": 9,
        },
    ],
}


def load_recent_hooks(account_id: str, limit: int = 15) -> list:
    """Collect recent hooks from history and used queue items to prevent premise recycling."""
    hooks = []
    history_path = HISTORY_DIR / f"{account_id}.json"
    if history_path.exists():
        try:
            entries = json.loads(history_path.read_text(encoding="utf-8"))
            hooks.extend(e.get("hook", "") for e in entries[-limit:] if e.get("hook"))
        except Exception:
            pass

    queue_path = QUEUES_DIR / f"{account_id}.json"
    if queue_path.exists():
        try:
            items = json.loads(queue_path.read_text(encoding="utf-8"))
            hooks.extend(i.get("hook", "") for i in items if i.get("used") and i.get("hook"))
        except Exception:
            pass

    # Deduplicate while preserving recency order
    seen = set()
    unique = []
    for h in reversed(hooks):
        if h and h not in seen:
            seen.add(h)
            unique.append(h)
    return unique[:limit]


def record_meme_history(account_id: str, content: Dict[str, Any], max_entries: int = 40) -> None:
    """Persist a generated meme's hook/punchline to data/history/<account_id>.json."""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    history_path = HISTORY_DIR / f"{account_id}.json"
    entries = []
    if history_path.exists():
        try:
            entries = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            entries = []

    entries.append(
        {
            "hook": content.get("hook", ""),
            "punchline": content.get("punchline", ""),
            "source_backend": content.get("source_backend", ""),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    entries = entries[-max_entries:]
    with open(history_path, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2)
        f.write("\n")


def build_prompt(data: Dict[str, Any], account_config: Dict[str, Any]) -> str:
    """Build a structured prompt using account-specific persona, pain points, and anti-repeat history."""
    featured = select_featured_pain_point(data)
    strategic = data.get("strategic_context", {})
    account_id = account_config.get("account_id", "")
    handle = account_config.get("handle", "@TicketQueueHell")
    default_tag = account_config.get("default_b_roll", "tired_desk")

    strategic_notes = []
    for key in ("educause_top_10_2026", "gartner_higher_ed_2026"):
        entries = strategic.get(key) or []
        strategic_notes.extend(entries)

    strategic_block = "\n".join(f"- {note}" for note in strategic_notes[:4]) or "- Everyday legacy tech friction"

    recent_hooks = load_recent_hooks(account_id, limit=15)
    avoid_block = ""
    if recent_hooks:
        bullets = "\n".join(f"- {h}" for h in recent_hooks)
        avoid_block = (
            "\n\nDO NOT REPEAT OR CLOSELY PARAPHRASE THESE RECENT JOKES/PREMISES "
            "(pick a genuinely different scenario or twist):\n"
            f"{bullets}"
        )

    return (
        f"Account: {handle}\n"
        f"Pain point source: {featured.get('source', 'trenches')}\n"
        f"Raw headline/complaint: {featured.get('title', '')}\n"
        f"Extra context: {featured.get('detail', '')}\n\n"
        f"Broader 2026 sector themes (use subtly when relevant):\n{strategic_block}"
        f"{avoid_block}\n\n"
        "TASK:\n"
        "Turn this into ONE deadpan, ultra-relatable Tweet-style meme card that a coworker "
        "would immediately drop into Slack or Teams. No hashtags inside the JSON text. "
        "Keep 'hook' under 125 characters and 'punchline' under 115 characters.\n\n"
        "Return ONLY a single valid JSON object matching this exact schema (no markdown fences):\n"
        "{\n"
        '  "hook": "1-sentence POV setup",\n'
        '  "punchline": "Short sharp follow-up / caption",\n'
        f'  "bg_video_tag": "server_room | office_chaos | tired_desk" (prefer "{default_tag}" if unsure),\n'
        '  "slack_shareability_score": 8\n'
        "}"
    )


def call_llm_opencode_zen(
    prompt: str,
    system_prompt: str,
    model: Optional[str] = None,
) -> str:
    """Call OpenCode Zen / local OpenAI-compatible chat completions endpoint."""
    selected_model = model or os.getenv("OPENCODE_MODEL") or "big-pickle"
    api_url = (os.getenv("OPENCODE_API_URL") or "http://localhost:8000").rstrip("/")
    token = os.getenv("OPENCODE_TOKEN", "")

    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    payload = {
        "model": selected_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 300,
        "temperature": 0.75,
    }

    logger.info(f"Calling OpenCode Zen ({selected_model}) at {api_url}...")
    resp = requests.post(f"{api_url}/chat/completions", json=payload, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def call_llm_together(
    prompt: str,
    system_prompt: str,
    model: Optional[str] = None,
) -> str:
    """Call Together.ai Chat Completions HTTP API (no fragile SDK version lock)."""
    api_key = os.getenv("TOGETHER_API_KEY")
    if not api_key:
        raise ValueError("TOGETHER_API_KEY not set in environment variables")

    selected_model = model or os.getenv("TOGETHER_MODEL") or "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": selected_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 300,
        "temperature": 0.75,
        "response_format": {"type": "json_object"},
    }

    logger.info(f"Calling Together.ai ({selected_model})...")
    resp = requests.post(
        "https://api.together.xyz/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def call_llm_openrouter(
    prompt: str,
    system_prompt: str,
    model: Optional[str] = None,
) -> str:
    """Call OpenRouter Chat Completions API."""
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise ValueError("OPENROUTER_API_KEY not set in environment variables")

    selected_model = model or os.getenv("OPENROUTER_MODEL") or "openrouter/free"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": os.getenv("OPENROUTER_SITE_URL", "https://github.com/galvanthony"),
        "X-Title": "Vertical Meme Network",
    }
    payload = {
        "model": selected_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 2048,
        "temperature": 0.75,
        "reasoning": {"exclude": True},
    }

    logger.info(f"Calling OpenRouter ({selected_model})...")
    last_err = None
    candidates = [selected_model]
    if selected_model != "nvidia/nemotron-3.5-super-vl:free":
        candidates.append("nvidia/nemotron-3.5-super-vl:free")
    if selected_model != "openrouter/free":
        candidates.append("openrouter/free")

    for attempt, candidate_model in enumerate(candidates, 1):
        req_payload = dict(payload, model=candidate_model)
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=req_payload,
            timeout=30,
        )
        if resp.status_code == 429 and attempt < len(candidates):
            last_err = ValueError(f"OpenRouter 429 rate-limited on {candidate_model}")
            logger.warning(str(last_err))
            continue
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"].get("content")
        if content and content.strip():
            return content
        last_err = ValueError(f"OpenRouter returned empty content for {candidate_model} (attempt {attempt})")
        logger.warning(str(last_err))
    raise last_err


def call_llm_gemini(
    prompt: str,
    system_prompt: str,
    model: Optional[str] = None,
) -> str:
    """Call Google Gemini API (free tier supported via GEMINI_API_KEY)."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not set in environment variables")

    selected_model = model or os.getenv("GEMINI_MODEL") or "gemini-3-flash-preview"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.75,
            "maxOutputTokens": 1024,
            "responseMimeType": "application/json",
        },
    }

    logger.info(f"Calling Gemini API ({selected_model})...")
    resp = requests.post(url, params={"key": api_key}, json=payload, timeout=30)
    resp.raise_for_status()
    candidates = resp.json().get("candidates", [])
    return candidates[0]["content"]["parts"][0]["text"]


def pop_queued_meme(account_id: str, mark_used: bool = True) -> Optional[Dict[str, Any]]:
    """Pop the next unused meme from data/queues/<account_id>.json."""
    queue_path = QUEUES_DIR / f"{account_id}.json"
    if not queue_path.exists():
        return None

    with open(queue_path, "r", encoding="utf-8") as f:
        items = json.load(f)

    for item in items:
        if not item.get("used", False):
            selected = dict(item)
            if mark_used:
                item["used"] = True
                item["used_at"] = datetime.now(timezone.utc).isoformat()
                with open(queue_path, "w", encoding="utf-8") as f:
                    json.dump(items, f, indent=2)
                    f.write("\n")
            logger.info(f"Popped queued meme {selected.get('id', '?')} for {account_id}")
            return selected

    logger.warning(f"Queue exhausted for {account_id} ({queue_path})")
    return None


def extract_json_from_response(response_text: str) -> Dict[str, Any]:
    """Extract a JSON object from raw LLM output (handles markdown fences)."""
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", response_text, re.DOTALL)
    if fence_match:
        return json.loads(fence_match.group(1))

    obj_match = re.search(r"\{.*\}", response_text, re.DOTALL)
    if obj_match:
        return json.loads(obj_match.group(0))

    raise ValueError(f"Could not extract JSON from LLM response: {response_text[:200]}")


def normalize_and_validate_content(
    content: Dict[str, Any],
    account_config: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate strict meme schema and coerce minor issues like invalid video tag."""
    hook = str(content.get("hook", "")).strip()
    punchline = str(content.get("punchline", "")).strip()

    if not hook:
        raise ValueError("Missing or empty 'hook' field in LLM output")
    if not punchline:
        raise ValueError("Missing or empty 'punchline' field in LLM output")

    default_tag = account_config.get("default_b_roll", "tired_desk")
    bg_tag = str(content.get("bg_video_tag", default_tag)).strip().lower()
    if bg_tag not in VALID_BG_TAGS:
        logger.warning(f"Invalid bg_video_tag '{bg_tag}', falling back to '{default_tag}'")
        bg_tag = default_tag if default_tag in VALID_BG_TAGS else "tired_desk"

    raw_score = content.get("slack_shareability_score", 7)
    try:
        score = int(round(float(raw_score)))
    except (TypeError, ValueError):
        score = 7
    score = max(1, min(10, score))

    return {
        "hook": hook,
        "punchline": punchline,
        "bg_video_tag": bg_tag,
        "slack_shareability_score": score,
    }


def build_instagram_caption(content: Dict[str, Any], account_config: Dict[str, Any]) -> str:
    """Assemble the Instagram Reel caption from punchline, share CTA, and hashtags."""
    cta = account_config.get("share_cta", "Send this to a coworker")
    hashtags = " ".join(account_config.get("hashtags", []))
    parts = [content["punchline"], "", f"{cta}.", "", hashtags]
    return "\n".join(parts).strip()


def generate_post_content(
    data: Dict[str, Any],
    account_config: Dict[str, Any],
    backend: Optional[str] = None,
    mark_queue_used: bool = True,
) -> Dict[str, Any]:
    """
    Generate validated meme JSON for the given account.

    Args:
        data: Output from fetch_network_pain_points()
        account_config: Entry from config/accounts.json
        backend: 'queue', 'gemini', 'openrouter', 'together', 'opencode', 'auto', or 'mock'
        mark_queue_used: Whether popping from data/queues/ marks the item used
    """
    account_id = account_config["account_id"]
    defaults = account_config.get("_defaults", {})
    chosen_backend = backend or os.getenv("LLM_BACKEND") or "auto"
    system_prompt = account_config.get("system_prompt", "")
    together_model = os.getenv("TOGETHER_MODEL") or defaults.get("together_model")

    prompt = build_prompt(data, account_config)
    source_used = chosen_backend

    if chosen_backend == "mock":
        pool = MOCK_MEMES.get(account_id, MOCK_MEMES["tier3_it"])
        raw_obj = dict(random.choice(pool))
        logger.info(f"Using deterministic mock meme for {account_id}")
    elif chosen_backend == "queue":
        queued = pop_queued_meme(account_id, mark_used=mark_queue_used)
        if not queued:
            raise RuntimeError(f"No unused memes left in data/queues/{account_id}.json")
        raw_obj = queued
    elif chosen_backend == "gemini":
        raw_text = call_llm_gemini(prompt, system_prompt)
        raw_obj = extract_json_from_response(raw_text)
    elif chosen_backend == "opencode":
        raw_text = call_llm_opencode_zen(prompt, system_prompt)
        raw_obj = extract_json_from_response(raw_text)
    elif chosen_backend == "openrouter":
        raw_text = call_llm_openrouter(prompt, system_prompt)
        raw_obj = extract_json_from_response(raw_text)
    elif chosen_backend == "together":
        raw_text = call_llm_together(prompt, system_prompt, model=together_model)
        raw_obj = extract_json_from_response(raw_text)
    elif chosen_backend == "auto":
        queued = pop_queued_meme(account_id, mark_used=mark_queue_used)
        if queued:
            raw_obj = queued
            source_used = "queue"
        else:
            raw_obj = None
            for name, fn in (
                ("gemini", lambda: call_llm_gemini(prompt, system_prompt) if os.getenv("GEMINI_API_KEY") else None),
                ("openrouter", lambda: call_llm_openrouter(prompt, system_prompt) if os.getenv("OPENROUTER_API_KEY") else None),
                ("together", lambda: call_llm_together(prompt, system_prompt, model=together_model) if os.getenv("TOGETHER_API_KEY") else None),
                ("opencode", lambda: call_llm_opencode_zen(prompt, system_prompt) if os.getenv("OPENCODE_API_URL") else None),
            ):
                try:
                    raw_text = fn()
                    if raw_text:
                        raw_obj = extract_json_from_response(raw_text)
                        source_used = name
                        break
                except Exception as exc:
                    logger.warning(f"Backend '{name}' failed ({exc}); trying next fallback...")
            if raw_obj is None:
                logger.warning("All live LLM backends unavailable/unconfigured; falling back to curated mock meme.")
                pool = MOCK_MEMES.get(account_id, MOCK_MEMES["tier3_it"])
                raw_obj = dict(random.choice(pool))
                source_used = "mock"
    else:
        raise ValueError(f"Unknown LLM backend: {chosen_backend}")

    validated = normalize_and_validate_content(raw_obj, account_config)
    validated["instagram_caption"] = build_instagram_caption(validated, account_config)
    validated["account_id"] = account_id
    validated["handle"] = account_config.get("handle", "")
    validated["source_backend"] = source_used

    logger.info(
        f"Meme content ready for {validated['handle']} "
        f"(bg={validated['bg_video_tag']}, slack_score={validated['slack_shareability_score']}/10)"
    )
    return validated
