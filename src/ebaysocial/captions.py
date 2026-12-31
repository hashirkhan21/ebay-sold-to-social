"""Captions and hashtags, sized for each network.

An AI model writes the caption when OPENAI_API_KEY is set (one short call per item,
a fraction of a cent). Without a key, or if the call fails, a template caption is
used, so a post is never blocked by the AI step.

Network limits applied after the caption is written:
  Instagram 2,200 chars and at most 30 hashtags; TikTok 2,200 chars;
  Threads 500 chars and one topic tag; Facebook keeps it short (3 tags).
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

LIMITS = {
    "instagram": {"chars": 2200, "tags": 30},
    "tiktok": {"chars": 2200, "tags": 8},
    "threads": {"chars": 500, "tags": 1},
    "facebook": {"chars": 2000, "tags": 3},
}

STOPWORDS = {
    "the", "and", "for", "with", "new", "used", "lot", "of", "in", "a", "an", "to",
    "size", "great", "condition", "vintage", "w", "nwt", "oem",
}

HOOKS = [
    "Guess what this sold for 👀",
    "Would you have paid this much? 🤔",
    "Sold! Swipe to see the price ➡️",
    "Another one off the shelf 📦",
]


def title_tags(title: str, max_tags: int = 5) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9]+", title)
    tags = []
    for w in words:
        if w.lower() in STOPWORDS or len(w) < 3:
            continue
        tag = "#" + w.lower()
        if tag not in tags:
            tags.append(tag)
    return tags[:max_tags]


def template_caption(item: dict, brand_tags: str, seed: int = 0) -> dict:
    hook = HOOKS[seed % len(HOOKS)]
    text = (f"{hook}\n\n{item['title']}\n\nSold on eBay. Follow for more finds and real sale prices.")
    tags = title_tags(item["title"]) + brand_tags.split()
    return {"text": text, "hashtags": dedupe(tags), "source": "template"}


def dedupe(tags: list[str]) -> list[str]:
    seen, out = set(), []
    for t in tags:
        t = "#" + t.lstrip("#").lower()
        if t not in seen and len(t) > 1:
            seen.add(t)
            out.append(t)
    return out


PROMPT = """You write social captions for an eBay reseller's brand.
Item: {title}
Description: {description}
The post shows the item first, then a second image revealing the sold price ({price}).
Do not state the price in the caption: the reveal image does that.
Return JSON: {{"text": "<2-3 short lines, one emoji max, ends with a question>", "hashtags": ["#tag", ...8 tags]}}"""


def ai_caption(item: dict, api_key: str, model: str | None = None, post=None) -> dict:
    model = model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    body = json.dumps({
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": PROMPT.format(
            title=item["title"], description=item.get("description", "")[:500],
            price=item["sold_price"])}],
    }).encode()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    send = post or _post
    data = json.loads(send("https://api.openai.com/v1/chat/completions", headers, body))
    parsed = json.loads(data["choices"][0]["message"]["content"])
    text = str(parsed["text"]).strip()
    if not text or item["sold_price"] in text:
        raise ValueError("caption empty or gives away the price")
    return {"text": text, "hashtags": dedupe([str(t) for t in parsed.get("hashtags", [])]), "source": "ai"}


def _post(url, headers, body):  # pragma: no cover - network
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def write_caption(item: dict, brand_tags: str, seed: int = 0, post=None) -> dict:
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        try:
            cap = ai_caption(item, key, post=post)
            cap["hashtags"] = dedupe(cap["hashtags"] + brand_tags.split())
            return cap
        except Exception as exc:  # any failure falls back, the post still goes out
            fallback = template_caption(item, brand_tags, seed)
            fallback["source"] = f"template (AI failed: {type(exc).__name__})"
            return fallback
    return template_caption(item, brand_tags, seed)


def for_network(caption: dict, network: str) -> str:
    lim = LIMITS[network]
    tags = caption["hashtags"][: lim["tags"]]
    tag_line = " ".join(tags)
    text = caption["text"]
    room = lim["chars"] - len(tag_line) - 2
    if len(text) > room:
        text = text[: max(room - 1, 0)].rsplit(" ", 1)[0] + "…"
    return f"{text}\n\n{tag_line}".strip()
