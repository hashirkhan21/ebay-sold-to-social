import json
import os
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ebaysocial import buffer, captions, ebay, images, scheduler, sheet

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "samples" / "fixtures"
NOW = datetime(2026, 12, 31, 13, 0, tzinfo=timezone.utc)


def order(oid, lines, cancel="NONE_REQUESTED", pay="PAID", created="2026-12-01T10:00:00.000Z"):
    return {"orderId": oid, "creationDate": created, "orderPaymentStatus": pay,
            "cancelStatus": {"cancelState": cancel},
            "lineItems": [{"lineItemId": lid, "legacyItemId": "9" + lid, "title": f"Item {lid}",
                           "lineItemCost": {"value": price, "currency": "USD"}} for lid, price in lines]}


class EbayTests(unittest.TestCase):
    def test_pagination_follows_total_and_window_filter(self):
        orders = [order(str(i), [(str(100 + i), "10.00")]) for i in range(5)]
        calls = []

        def get(url, headers):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            calls.append(q)
            off, lim = int(q["offset"][0]), int(q["limit"][0])
            return json.dumps({"total": 5, "orders": orders[off:off + lim]}).encode()

        with mock.patch.object(ebay, "PAGE_SIZE", 2):
            got = ebay.fetch_orders("T", NOW, 90, get=get)
        self.assertEqual(len(got), 5)
        self.assertEqual([c["offset"][0] for c in calls], ["0", "2", "4"])
        self.assertEqual(calls[0]["filter"][0], "creationdate:[2026-10-02T13:00:00.000Z..]")

    def test_status_mapping(self):
        self.assertEqual(ebay.order_status(order("1", [], cancel="CANCELED")), "cancelled")
        self.assertEqual(ebay.order_status(order("1", [], cancel="IN_PROGRESS")), "pending_cancel")
        self.assertEqual(ebay.order_status(order("1", [], pay="FULLY_REFUNDED")), "refunded")
        self.assertEqual(ebay.order_status(order("1", [], pay="PARTIALLY_REFUNDED")), "ok")
        self.assertEqual(ebay.order_status({"orderId": "1"}), "ok")

    def test_one_row_per_line_item_with_price_and_date(self):
        items = ebay.items_from_orders([order("A", [("1", "245"), ("2", "38.99")])])
        self.assertEqual([(i.line_item_id, i.sold_price, i.sale_date) for i in items],
                         [("1", "245.00", "2026-12-01"), ("2", "38.99", "2026-12-01")])

    def test_get_item_parsing_and_description_cleanup(self):
        photo, desc = ebay.parse_get_item((FX / "getitem" / "385900000002.xml").read_bytes())
        self.assertTrue(photo.startswith("https://i.ebayimg.com/"))
        self.assertNotIn("<", desc)
        self.assertIn("Ships fast & packed well.", desc)

    def test_get_item_failure_raises(self):
        xml = b'<GetItemResponse xmlns="urn:ebay:apis:eBLBaseComponents"><Ack>Failure</Ack><Errors><LongMessage>Invalid item</LongMessage></Errors></GetItemResponse>'
        with self.assertRaisesRegex(ValueError, "Invalid item"):
            ebay.parse_get_item(xml)

    def test_listing_details_only_fetched_for_postable_items(self):
        items = ebay.items_from_orders([order("A", [("1", "5")]), order("B", [("2", "5")], cancel="CANCELED")])
        asked = []

        def post(url, headers, body):
            asked.append(body)
            return (FX / "getitem" / "385900000001.xml").read_bytes()

        ebay.add_listing_details(items, "T", post=post)
        self.assertEqual(len(asked), 1)
        self.assertTrue(items[0].photo_url)
        self.assertEqual(items[1].photo_url, "")

    def test_token_is_xml_escaped(self):
        self.assertIn(b"a&amp;b&lt;", ebay.get_item_xml_request("a&b<", "1"))


class SheetTests(unittest.TestCase):
    def test_merge_never_duplicates_and_keeps_owner_choices(self):
        first = ebay.items_from_orders([order("A", [("1", "5"), ("2", "6")])])
        rows, stats = sheet.merge_items([], first)
        self.assertEqual(stats["added"], 2)
        rows[0]["publish"], rows[0]["caption"] = "TRUE", "mine"
        rows, stats = sheet.merge_items(rows, first)
        self.assertEqual((len(rows), stats["added"], stats["unchanged"]), (2, 0, 2))
        self.assertEqual((rows[0]["publish"], rows[0]["caption"]), ("TRUE", "mine"))

    def test_cancel_after_tick_clears_publish(self):
        rows, _ = sheet.merge_items([], ebay.items_from_orders([order("A", [("1", "5")])]))
        rows[0]["publish"] = "TRUE"
        rows, stats = sheet.merge_items(rows, ebay.items_from_orders([order("A", [("1", "5")], cancel="IN_PROGRESS")]))
        self.assertEqual((rows[0]["status"], rows[0]["publish"], stats["updated_status"]), ("pending_cancel", "FALSE", 1))

    def test_dead_orders_never_enter_dashboard(self):
        rows, stats = sheet.merge_items([], ebay.items_from_orders([order("A", [("1", "5")], pay="FULLY_REFUNDED")]))
        self.assertEqual((rows, stats["skipped_new_cancelled"]), ([], 1))

    def test_checkbox_values(self):
        for v in ("TRUE", "true", "Yes", "1", "x"):
            self.assertTrue(sheet.is_true(v))
        for v in ("", "FALSE", "no", "0"):
            self.assertFalse(sheet.is_true(v))

    def test_settings_round_trip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "Settings.csv"
            sheet.save_settings(p, {"paused": "TRUE", "interval_hours": "3"})
            s = sheet.load_settings(p)
        self.assertEqual((s["paused"], s["interval_hours"], s["networks"]),
                         ("TRUE", "3", "facebook,instagram,threads,tiktok"))


class ImageTests(unittest.TestCase):
    def test_price_labels(self):
        self.assertEqual(images.price_label("245.00"), "$245")
        self.assertEqual(images.price_label("1234.5"), "$1,234.50")
        self.assertEqual(images.price_label("20", "GBP"), "£20")

    def test_cloudinary_text_escaping(self):
        self.assertEqual(images.cloudinary_text("Lot of 12, 1968/72 $5"), "Lot%20of%2012%252C%201968%252F72%20%245")

    def test_cloudinary_urls(self):
        url = images.cloudinary_reveal_url("c1", "ebay/123", "$1,250")
        self.assertTrue(url.startswith("https://res.cloudinary.com/c1/image/upload/"))
        self.assertIn("l_ebay:123,", url)
        self.assertIn("%241%252C250", url)
        self.assertTrue(url.endswith("/brand_reveal_bg.jpg"))
        intro = images.cloudinary_intro_url("c1", "ebay/123", "A" * 200)
        self.assertIn("w_1080,h_1350", intro)
        self.assertLess(len(intro), 600)

    def test_local_render_sizes(self):
        import tempfile
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            photo = FX / "photos" / "SAMPLE0001.jpg"
            a = images.render_intro(photo, "A very long title " * 8, "Brand", Path(d) / "a.jpg")
            b = images.render_reveal(photo, "$389.99", "Brand", "@b", Path(d) / "b.jpg")
            self.assertEqual(Image.open(a).size, (1080, 1350))
            self.assertEqual(Image.open(b).size, (1080, 1350))


ITEM = {"title": "Sony Walkman WM-F45 Cassette Player", "sold_price": "112.50", "description": "d"}


class CaptionTests(unittest.TestCase):
    def test_template_used_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            cap = captions.write_caption(ITEM, "#ebay #resale")
        self.assertEqual(cap["source"], "template")
        self.assertNotIn("112", cap["text"])
        self.assertIn("#walkman", cap["hashtags"])
        self.assertIn("#resale", cap["hashtags"])

    def test_ai_caption_used_and_brand_tags_added(self):
        reply = {"choices": [{"message": {"content": json.dumps(
            {"text": "Retro sound is back. Did you own one?", "hashtags": ["walkman", "#Retro"]})}}]}
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "k"}):
            cap = captions.write_caption(ITEM, "#ebay", post=lambda u, h, b: json.dumps(reply).encode())
        self.assertEqual(cap["source"], "ai")
        self.assertEqual(cap["hashtags"], ["#walkman", "#retro", "#ebay"])

    def test_ai_failure_or_price_leak_falls_back(self):
        leak = {"choices": [{"message": {"content": json.dumps({"text": "Sold for 112.50!", "hashtags": []})}}]}
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "k"}):
            cap = captions.write_caption(ITEM, "", post=lambda u, h, b: json.dumps(leak).encode())
            self.assertTrue(cap["source"].startswith("template (AI failed"))

            def boom(u, h, b):
                raise OSError("timeout")
            cap = captions.write_caption(ITEM, "", post=boom)
            self.assertIn("OSError", cap["source"])

    def test_network_limits(self):
        cap = {"text": "word " * 200, "hashtags": [f"#t{i}" for i in range(40)]}
        threads = captions.for_network(cap, "threads")
        self.assertLessEqual(len(threads), 500)
        self.assertEqual(threads.count("#"), 1)
        insta = captions.for_network(cap, "instagram")
        self.assertEqual(insta.count("#"), 30)
        self.assertEqual(captions.for_network(cap, "facebook").count("#"), 3)


def ready_item(lid, date="2026-12-01", status="ok", publish="TRUE"):
    return {"line_item_id": lid, "title": f"Item {lid}", "sale_date": date, "status": status,
            "publish": publish, "intro_image": "i.jpg", "reveal_image": "r.jpg",
            "caption": json.dumps({"text": "hi", "hashtags": ["#a"]})}


SETTINGS = dict(sheet.DEFAULT_SETTINGS, timezone="UTC", post_from_hour="0", post_until_hour="24",
                networks="facebook,tiktok")
cap_for = lambda it: json.loads(it["caption"])  # noqa: E731


class SchedulerTests(unittest.TestCase):
    def test_posts_oldest_ticked_item_to_every_network(self):
        items = [ready_item("2", "2026-12-05"), ready_item("1", "2026-12-01"), ready_item("3", publish="FALSE")]
        log, fake = [], buffer.FakeBuffer()
        res = scheduler.run_once(items, log, SETTINGS, NOW, fake, cap_for)
        self.assertEqual(res["line_item_id"], "1")
        self.assertEqual([p["channel"] for p in fake.posts], ["facebook", "tiktok"])
        self.assertEqual(fake.posts[0]["images"], ["i.jpg", "r.jpg"])
        self.assertTrue(items[1]["posted_at"])

    def test_interval_pause_and_hours(self):
        items, log, fake = [ready_item("1"), ready_item("2")], [], buffer.FakeBuffer()
        scheduler.run_once(items, log, SETTINGS, NOW, fake, cap_for)
        self.assertEqual(scheduler.run_once(items, log, SETTINGS, NOW + timedelta(minutes=90), fake, cap_for)["action"], "wait")
        paused = dict(SETTINGS, paused="TRUE")
        self.assertEqual(scheduler.run_once(items, log, paused, NOW + timedelta(hours=3), fake, cap_for)["reason"],
                         "paused in Settings")
        night = dict(SETTINGS, post_from_hour="8", post_until_hour="22")
        self.assertIn("outside posting hours",
                      scheduler.run_once(items, log, night, NOW.replace(hour=3) + timedelta(days=1), fake, cap_for)["reason"])
        self.assertEqual(scheduler.run_once(items, log, SETTINGS, NOW + timedelta(hours=2), fake, cap_for)["line_item_id"], "2")

    def test_never_posts_twice_even_if_run_repeatedly(self):
        items, log, fake = [ready_item("1")], [], buffer.FakeBuffer()
        t = NOW
        for _ in range(20):
            scheduler.run_once(items, log, SETTINGS, t, fake, cap_for)
            t += timedelta(hours=2)
        self.assertEqual(len(fake.posts), 2)

    def test_cancelled_or_unprepared_items_are_skipped(self):
        items = [ready_item("1", status="pending_cancel"), dict(ready_item("2"), reveal_image="")]
        res = scheduler.run_once(items, [], SETTINGS, NOW, buffer.FakeBuffer(), cap_for)
        self.assertEqual(res["reason"], "nothing ticked and ready")

    def test_failed_network_retried_without_waiting_then_skipped(self):
        items, log, errors = [ready_item("1"), ready_item("2", "2026-12-09")], [], []
        fake = buffer.FakeBuffer(fail_networks={"tiktok"})
        r1 = scheduler.run_once(items, log, SETTINGS, NOW, fake, cap_for, errors)
        r2 = scheduler.run_once(items, log, SETTINGS, NOW + timedelta(minutes=15), fake, cap_for, errors)
        self.assertEqual((r1["action"], r2["action"]), ("posted", "retried"))
        self.assertEqual(list(r2["results"]), ["tiktok"])  # facebook not posted again
        r3 = scheduler.run_once(items, log, SETTINGS, NOW + timedelta(minutes=30), fake, cap_for, errors)
        self.assertIn("skipped after 3", r3["results"]["tiktok"])
        self.assertEqual(len(errors), 3)
        # queue moves on after the normal interval from the last attempt
        r4 = scheduler.run_once(items, log, SETTINGS, NOW + timedelta(hours=2, minutes=30), fake, cap_for, errors)
        self.assertEqual(r4["line_item_id"], "2")

    def test_retry_succeeds_when_network_recovers(self):
        items, log = [ready_item("1")], []
        fake = buffer.FakeBuffer(fail_networks={"tiktok"})
        scheduler.run_once(items, log, SETTINGS, NOW, fake, cap_for)
        self.assertNotIn("posted_at", items[0])
        fake.fail_networks = set()
        scheduler.run_once(items, log, SETTINGS, NOW + timedelta(minutes=15), fake, cap_for)
        self.assertEqual(sorted(r["network"] for r in log), ["facebook", "tiktok"])
        self.assertTrue(items[0]["posted_at"])


class BufferClientTests(unittest.TestCase):
    def test_upload_poll_and_create_post(self):
        sent, sleeps = [], []
        polls = iter([{"data": {"asset": {"id": "a1", "status": "processing"}}},
                      {"data": {"asset": {"id": "a1", "status": "ready"}}}])

        def send(url, body):
            sent.append((url, body))
            if url == buffer.UPLOAD_FROM_URL:
                return {"id": "a1" if "intro" in body["url"] else "a2",
                        "status": "processing" if "intro" in body["url"] else "ready"}
            if "asset(" in body["query"]:
                return next(polls)
            return {"data": {"createPost": {"post": {"id": "p9", "dueAt": None}}}}

        client = buffer.BufferClient("key", send=send, sleep=sleeps.append)
        pid = client.create_post("chan", "hello", ["https://x/intro.jpg", "https://x/reveal.jpg"])
        self.assertEqual(pid, "p9")
        self.assertEqual(sleeps, [5, 10])
        inp = sent[-1][1]["variables"]["input"]
        self.assertEqual(inp["assets"], [{"image": {"id": "a1"}}, {"image": {"id": "a2"}}])
        self.assertEqual((inp["mode"], inp["schedulingType"]), ("addToQueue", "automatic"))

    def test_create_post_error_raises(self):
        def send(url, body):
            if url == buffer.UPLOAD_FROM_URL:
                return {"id": "a", "status": "ready"}
            return {"data": {"createPost": {"message": "Channel disconnected"}}}
        with self.assertRaisesRegex(buffer.BufferError, "Channel disconnected"):
            buffer.BufferClient("k", send=send).create_post("c", "t", ["u"], due_at="2026-12-31T15:00:00Z")


class DemoTest(unittest.TestCase):
    def test_demo_runs_end_to_end(self):
        from ebaysocial import demo
        report = demo.main().read_text()
        self.assertIn("0 duplicates", report)
        self.assertIn("pending_cancel", report)
        log = sheet.read_csv(ROOT / "samples" / "output" / "sheet" / "PostLog.csv")
        self.assertFalse(any(r["line_item_id"] == "10008" for r in log))  # cancelled farm order


if __name__ == "__main__":
    unittest.main()
