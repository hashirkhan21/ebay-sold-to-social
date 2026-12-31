"""Generate the fictional sample data used by the demo and tests.

Everything here is made up: order numbers, item ids, titles, prices and the
"photos" (simple drawings labelled SAMPLE PHOTO). Re-run to rebuild samples/fixtures.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
FX = ROOT / "samples" / "fixtures"

# (order id, created, cancelState, paymentStatus, [(line id, item id, title, price)])
ORDERS = [
    ("01-11111-00001", "2026-10-08T15:02:11.000Z", "NONE_REQUESTED", "PAID",
     [("10001", "385900000001", "Vintage Pyrex 4 Piece Primary Colors Mixing Bowl Set", "64.00")]),
    ("01-11111-00002", "2026-11-02T19:40:55.000Z", "NONE_REQUESTED", "PAID",
     [("10002", "385900000002", "Sony Walkman WM-F45 Cassette Player FM Radio Tested Working", "112.50")]),
    ("01-11111-00003", "2026-11-19T01:13:09.000Z", "CANCELED", "FULLY_REFUNDED",
     [("10003", "385900000003", "Canon AE-1 Program 35mm Film Camera with 50mm f1.8 Lens", "158.00")]),
    ("01-11111-00004", "2026-12-03T22:51:30.000Z", "NONE_REQUESTED", "PAID",
     [("10004", "385900000004", "Lot of 12 Hot Wheels Redline Diecast Cars 1968-1972", "245.00"),
      ("10005", "385900000005", "Hot Wheels Redline Collector Case 24 Car", "38.99")]),
    ("01-11111-00005", "2026-12-11T16:20:00.000Z", "NONE_REQUESTED", "FULLY_REFUNDED",
     [("10006", "385900000006", "Le Creuset Enameled Cast Iron Dutch Oven 5.5 Qt Flame", "189.00")]),
    ("01-11111-00006", "2026-12-18T13:05:42.000Z", "NONE_REQUESTED", "PAID",
     [("10007", "385900000007", "Nike Air Jordan 1 Retro High OG Size 10 Chicago 2015", "389.99")]),
    ("01-11111-00007", "2026-12-27T20:31:17.000Z", "NONE_REQUESTED", "PAID",
     [("10008", "385900000008", "Fisher-Price Little People Play Family Farm 1970s Complete", "74.95")]),
]

# Next day's import: order 7 gets a cancel request, a new sale arrives.
DAY2_CHANGES = {
    "cancel": "01-11111-00007",
    "new": ("01-11111-00008", "2026-12-30T17:44:03.000Z", "NONE_REQUESTED", "PAID",
            [("10009", "385900000009", "Pendleton Board Shirt Wool Plaid Mens Large 1960s", "96.00")]),
}

COLORS = ["#d8572a", "#2a9d8f", "#6c5b7b", "#e9c46a", "#264653", "#c06c84", "#457b9d", "#8ab17d", "#bc6c25"]


def order_json(order):
    oid, created, cancel, pay, lines = order
    return {
        "orderId": oid, "creationDate": created, "orderPaymentStatus": pay,
        "cancelStatus": {"cancelState": cancel},
        "lineItems": [{"lineItemId": lid, "legacyItemId": iid, "title": t, "quantity": 1,
                       "lineItemCost": {"value": p, "currency": "USD"}} for lid, iid, t, p in lines],
    }


def get_item_xml(item_id, title, photo):
    desc = f"<p><b>{title}</b></p><p>Sample listing description for the demo. Ships fast &amp; packed well.</p>"
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<GetItemResponse xmlns="urn:ebay:apis:eBLBaseComponents">'
            f"<Ack>Success</Ack><Item><ItemID>{item_id}</ItemID><Title>{title}</Title>"
            f"<Description><![CDATA[{desc}]]></Description>"
            f"<PictureDetails><PictureURL>{photo}</PictureURL></PictureDetails></Item></GetItemResponse>\n")


def sample_photo(path: Path, title: str, color: str, i: int):
    img = Image.new("RGB", (1200, 1200), "#f4f1ea")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 820, 1200, 1200), fill="#e2ddd2")
    shapes = [lambda: d.ellipse((300, 260, 900, 860), fill=color),
              lambda: d.rounded_rectangle((280, 300, 920, 820), radius=60, fill=color),
              lambda: d.polygon([(600, 220), (930, 840), (270, 840)], fill=color)]
    shapes[i % 3]()
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
    d.text((40, 40), "SAMPLE PHOTO", font=font, fill="#9a9488")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=88)


def main():
    all_orders = ORDERS + [DAY2_CHANGES["new"]]
    day1 = [order_json(o) for o in ORDERS]
    day2 = [order_json(o) for o in all_orders]
    for o in day2:
        if o["orderId"] == DAY2_CHANGES["cancel"]:
            o["cancelStatus"]["cancelState"] = "IN_PROGRESS"
    (FX / "getitem").mkdir(parents=True, exist_ok=True)
    for name, orders in (("orders-day1.json", day1), ("orders-day2.json", day2)):
        (FX / name).write_text(json.dumps({"total": len(orders), "orders": orders}, indent=1) + "\n")
    n = 0
    for _, _, _, _, lines in all_orders:
        for lid, iid, title, _ in lines:
            photo_url = f"https://i.ebayimg.com/images/g/SAMPLE{iid[-4:]}/s-l1600.jpg"
            (FX / "getitem" / f"{iid}.xml").write_text(get_item_xml(iid, title, photo_url))
            sample_photo(FX / "photos" / f"SAMPLE{iid[-4:]}.jpg", title, COLORS[n % len(COLORS)], n)
            n += 1
    print(f"wrote fixtures for {n} items to {FX}")


if __name__ == "__main__":
    main()
