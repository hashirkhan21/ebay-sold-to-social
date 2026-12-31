"""Every-two-hours publisher.

Runs on a timer (Make.com scheduling: every 15 min, or exactly every 2 hours). Each run:
  1. stops if Settings says paused, or it's outside posting hours
  2. stops if the last post was less than interval_hours ago
  3. picks the oldest ticked item that is still `ok` (not cancelled or refunded)
     and not yet posted to every network
  4. posts it to each network it hasn't reached yet, writing a PostLog row per network

Because the log is per (item, network), a run that fails halfway (say TikTok is down)
retries only TikTok next time. Nothing is ever posted twice.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .captions import for_network
from .sheet import is_true


def posted_pairs(log: list[dict]) -> set[tuple[str, str]]:
    return {(r["line_item_id"], r["network"]) for r in log}


def last_post_time(log: list[dict]) -> datetime | None:
    times = [datetime.fromisoformat(r["posted_at"]) for r in log if r.get("posted_at")]
    return max(times) if times else None


def networks_of(settings: dict) -> list[str]:
    return [n.strip() for n in settings["networks"].split(",") if n.strip()]


def why_not_now(settings: dict, log: list[dict], now: datetime, retrying: bool = False) -> str | None:
    if is_true(settings.get("paused", "FALSE")):
        return "paused in Settings"
    local = now.astimezone(ZoneInfo(settings.get("timezone", "UTC")))
    start, end = int(settings.get("post_from_hour", 0)), int(settings.get("post_until_hour", 24))
    if not (start <= local.hour < end):
        return f"outside posting hours ({start}:00-{end}:00 {local.tzname()})"
    if retrying:  # finish a half-posted item without waiting another interval
        return None
    last = last_post_time(log)
    interval = timedelta(hours=float(settings.get("interval_hours", 2)))
    if last and now - last < interval - timedelta(minutes=1):
        return f"last post {int((now - last).total_seconds() // 60)} min ago"
    return None


def next_item(items: list[dict], log: list[dict], networks: list[str]) -> dict | None:
    done = posted_pairs(log)
    ready = [
        it for it in items
        if is_true(it.get("publish", ""))
        and it.get("status") == "ok"
        and it.get("intro_image") and it.get("reveal_image") and it.get("caption")
        and any((it["line_item_id"], n) not in done for n in networks)
    ]
    ready.sort(key=lambda it: (it.get("sale_date", ""), it["line_item_id"]))
    return ready[0] if ready else None


MAX_ATTEMPTS = 3


def run_once(items, log, settings, now, poster, caption_for, errors: list | None = None) -> dict:
    """One scheduler tick. Mutates `log`, `errors` and the posted item. Returns what happened.

    A network that fails MAX_ATTEMPTS times for the same item gets a "skipped" log row,
    so one broken connection can't hold up the rest of the queue.
    """
    errors = errors if errors is not None else []
    networks = networks_of(settings)
    done = posted_pairs(log)
    started = {lid for lid, _ in done}
    item = next_item([it for it in items if it["line_item_id"] in started], log, networks)
    retrying = item is not None
    reason = why_not_now(settings, log, now, retrying=retrying)
    if reason:
        return {"action": "wait", "reason": reason}
    if item is None:
        item = next_item(items, log, networks)
    if item is None:
        return {"action": "wait", "reason": "nothing ticked and ready"}
    results = {}
    for net in networks:
        if (item["line_item_id"], net) in done:
            continue
        try:
            text = for_network(caption_for(item), net)
            post_id = poster.create_post(net, text, [item["intro_image"], item["reveal_image"]])
        except Exception as exc:
            errors.append({"line_item_id": item["line_item_id"], "network": net,
                           "error": str(exc)[:200], "at": now.isoformat()})
            tries = sum(1 for e in errors if e["line_item_id"] == item["line_item_id"] and e["network"] == net)
            if tries >= MAX_ATTEMPTS:
                log.append({"line_item_id": item["line_item_id"], "network": net,
                            "post_id": f"SKIPPED after {tries} failures", "posted_at": now.isoformat()})
                results[net] = f"skipped after {tries} failures: {exc}"
            else:
                results[net] = f"failed (try {tries} of {MAX_ATTEMPTS}): {exc}"
            continue
        log.append({"line_item_id": item["line_item_id"], "network": net,
                    "post_id": post_id, "posted_at": now.isoformat()})
        results[net] = post_id
    if all((item["line_item_id"], n) in posted_pairs(log) for n in networks):
        item["posted_at"] = now.isoformat()
    return {"action": "retried" if retrying else "posted", "item": item["title"], "line_item_id": item["line_item_id"], "results": results}
