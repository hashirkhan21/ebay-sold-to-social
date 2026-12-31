"""eBay sold orders -> one row per sold item.

Two eBay calls are used:
  * Sell Fulfillment API  GET /sell/fulfillment/v1/order  (sold orders, prices, dates,
    cancel state). Scope: https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly
  * Trading API GetItem   (the listing's own photos and description, which the
    Fulfillment API does not return)

Everything that touches the network goes through `http_get` / `http_post`, so tests
and the offline demo swap them for fixtures.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone

FULFILLMENT_URL = "https://api.ebay.com/sell/fulfillment/v1/order"
TRADING_URL = "https://api.ebay.com/ws/api.dll"
PAGE_SIZE = 200

# Orders in these states never get posted.
SKIP_CANCEL_STATES = {"CANCELED", "IN_PROGRESS"}  # IN_PROGRESS = buyer asked to cancel
SKIP_PAYMENT_STATES = {"FULLY_REFUNDED", "FAILED", "PENDING"}


@dataclass
class SoldItem:
    line_item_id: str          # unique per sold item, used as the dedupe key everywhere
    order_id: str
    legacy_item_id: str
    title: str
    sold_price: str            # "149.99"
    currency: str
    sale_date: str             # ISO date "2026-12-20"
    photo_url: str = ""
    description: str = ""
    status: str = "ok"         # ok | cancelled | refunded | pending_cancel

    def to_row(self) -> dict:
        return asdict(self)


def http_get(url: str, headers: dict) -> bytes:  # pragma: no cover - network
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def http_post(url: str, headers: dict, body: bytes) -> bytes:  # pragma: no cover - network
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def order_window_filter(now: datetime, days: int) -> str:
    start = (now - timedelta(days=days)).astimezone(timezone.utc)
    return "creationdate:[%s..]" % start.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def fetch_orders(token: str, now: datetime, days: int = 90, get=http_get) -> list[dict]:
    """All orders created in the last `days` days, following pagination."""
    orders: list[dict] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode(
            {"filter": order_window_filter(now, days), "limit": PAGE_SIZE, "offset": offset}
        )
        page = json.loads(get(f"{FULFILLMENT_URL}?{query}", {"Authorization": f"Bearer {token}"}))
        batch = page.get("orders", [])
        orders.extend(batch)
        total = int(page.get("total", 0))
        offset += len(batch)
        if not batch or offset >= total:
            return orders


def order_status(order: dict) -> str:
    cancel = (order.get("cancelStatus") or {}).get("cancelState", "NONE_REQUESTED")
    if cancel == "CANCELED":
        return "cancelled"
    if cancel == "IN_PROGRESS":
        return "pending_cancel"
    payment = order.get("orderPaymentStatus", "PAID")
    if payment == "FULLY_REFUNDED":
        return "refunded"
    if payment in SKIP_PAYMENT_STATES:
        return "unpaid"
    return "ok"


def items_from_orders(orders: list[dict]) -> list[SoldItem]:
    items = []
    for order in orders:
        status = order_status(order)
        sale_date = (order.get("creationDate") or "")[:10]
        for li in order.get("lineItems", []):
            # lineItemCost is the price of the line (all units); fall back to total.
            cost = li.get("lineItemCost") or li.get("total") or {}
            items.append(
                SoldItem(
                    line_item_id=str(li["lineItemId"]),
                    order_id=str(order["orderId"]),
                    legacy_item_id=str(li.get("legacyItemId", "")),
                    title=li.get("title", "").strip(),
                    sold_price=f"{float(cost.get('value', 0)):.2f}",
                    currency=cost.get("currency", "USD"),
                    sale_date=sale_date,
                    status=status,
                )
            )
    return items


NS = {"e": "urn:ebay:apis:eBLBaseComponents"}


def get_item_xml_request(token: str, legacy_item_id: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<GetItemRequest xmlns="urn:ebay:apis:eBLBaseComponents">'
        f"<RequesterCredentials><eBayAuthToken>{html.escape(token)}</eBayAuthToken></RequesterCredentials>"
        f"<ItemID>{html.escape(legacy_item_id)}</ItemID>"
        "<DetailLevel>ReturnAll</DetailLevel>"
        "</GetItemRequest>"
    ).encode()


def parse_get_item(xml_bytes: bytes) -> tuple[str, str]:
    """Return (first photo URL, plain-text description) from a GetItem response."""
    root = ET.fromstring(xml_bytes)
    ack = root.findtext("e:Ack", default="", namespaces=NS)
    if ack not in ("Success", "Warning"):
        raise ValueError("GetItem failed: " + (root.findtext(".//e:LongMessage", "", NS) or ack))
    photo = root.findtext(".//e:PictureDetails/e:PictureURL", default="", namespaces=NS)
    desc = root.findtext(".//e:Item/e:Description", default="", namespaces=NS)
    return photo.strip(), clean_description(desc)


def clean_description(raw_html: str, limit: int = 600) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw_html or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def add_listing_details(items: list[SoldItem], token: str, post=http_post) -> None:
    """Fill photo_url and description for items that will be shown (status ok)."""
    headers = {
        "X-EBAY-API-CALL-NAME": "GetItem",
        "X-EBAY-API-SITEID": "0",
        "X-EBAY-API-COMPATIBILITY-LEVEL": "1193",
        "Content-Type": "text/xml",
    }
    for item in items:
        if item.status != "ok" or item.photo_url or not item.legacy_item_id:
            continue
        photo, desc = parse_get_item(post(TRADING_URL, headers, get_item_xml_request(token, item.legacy_item_id)))
        item.photo_url, item.description = photo, desc
