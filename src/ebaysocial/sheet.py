"""The dashboard: a Google Sheet with three tabs.

  Items    one row per sold item. The owner ticks `publish` on the phone.
  PostLog  one row per (item, network) that was posted. This is the no-duplicates record.
  Settings key/value rows: paused, interval_hours, networks, posting hours, brand.

In Make.com the Google Sheets modules read and write these tabs. Here the same tabs
are CSV files so the logic can be run and tested without a Google account.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .ebay import SoldItem

ITEM_COLUMNS = [
    "publish", "status", "title", "sold_price", "currency", "sale_date",
    "photo_url", "description", "order_id", "line_item_id", "legacy_item_id",
    "intro_image", "reveal_image", "caption", "posted_at",
]
LOG_COLUMNS = ["line_item_id", "network", "post_id", "posted_at"]

DEFAULT_SETTINGS = {
    "paused": "FALSE",
    "interval_hours": "2",
    "networks": "facebook,instagram,threads,tiktok",
    "post_from_hour": "8",      # local time, inclusive
    "post_until_hour": "22",    # local time, exclusive
    "timezone": "America/New_York",
    "brand_name": "Your Store",
    "brand_handle": "@yourstore",
    "brand_tags": "#ebayseller #reseller #soldonebay",
}


def is_true(value: str) -> bool:
    return str(value).strip().upper() in {"TRUE", "YES", "1", "Y", "X", "✓"}


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})


def merge_items(existing: list[dict], incoming: list[SoldItem]) -> tuple[list[dict], dict]:
    """Add new sold items, never duplicate a row, never undo the owner's choices.

    * a line item already in the sheet keeps its publish tick, caption and images
    * an item that became cancelled/refunded since the last import is updated and
      its publish tick is cleared, so it can't go out
    * new rows arrive unticked
    """
    by_id = {row["line_item_id"]: row for row in existing}
    stats = {"added": 0, "updated_status": 0, "unchanged": 0, "skipped_new_cancelled": 0}
    for item in incoming:
        row = by_id.get(item.line_item_id)
        if row is None:
            if item.status in ("cancelled", "refunded", "unpaid"):
                # never seen and already dead: keep it out of the dashboard entirely
                stats["skipped_new_cancelled"] += 1
                continue
            new = item.to_row()
            new.update(publish="FALSE", intro_image="", reveal_image="", caption="", posted_at="")
            existing.append(new)
            by_id[item.line_item_id] = new
            stats["added"] += 1
            continue
        if row.get("status") != item.status:
            row["status"] = item.status
            if item.status != "ok":
                row["publish"] = "FALSE"
            stats["updated_status"] += 1
        else:
            stats["unchanged"] += 1
        for key in ("photo_url", "description"):
            if not row.get(key) and getattr(item, key):
                row[key] = getattr(item, key)
    existing.sort(key=lambda r: r.get("sale_date", ""), reverse=True)
    return existing, stats


def load_settings(path: Path) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    for row in read_csv(path):
        if row.get("key"):
            settings[row["key"].strip()] = row.get("value", "").strip()
    return settings


def save_settings(path: Path, settings: dict) -> None:
    write_csv(path, [{"key": k, "value": v} for k, v in settings.items()], ["key", "value"])
