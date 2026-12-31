# eBay sold items → branded posts on Facebook, Instagram, Threads and TikTok

[![tests](https://github.com/hashirkhan21/ebay-sold-to-social/actions/workflows/tests.yml/badge.svg)](https://github.com/hashirkhan21/ebay-sold-to-social/actions/workflows/tests.yml)

A low-cost publishing system for an eBay reseller's brand:

1. **Import** sold orders from eBay (first 90 days, then daily): photo, title, description, real sold price, sale date. Cancelled, refunded and pending-cancel orders are kept out.
2. **Pick** on your phone: a Google Sheet is the dashboard. Tick the items you want posted.
3. **Two images per item**, rendered by Cloudinary from your logo and template: the item photo, then a "SOLD FOR" reveal.
4. **Captions and hashtags** written by AI (falls back to a template if the AI call fails), cut to each network's limits.
5. **Publish every 2 hours** through Buffer to all four networks, with a pause switch and posting hours in the Sheet. A log per item and network means nothing posts twice, and a network that's down is retried on its own.

Everything runs on the owner's own accounts (Make.com, Google, Cloudinary, OpenAI, Buffer). No server, nothing for a freelancer to keep running.

![Intro photo and sold-price reveal for two sample items](docs/preview.jpg)
*Images from the offline demo. The "photos" are drawn placeholders, all data is fictional.*

## What's in here

| Path | What it is |
|---|---|
| `docs/make-scenarios.md` | The Make.com build, module by module, for the three scenarios (import, prepare, publish) |
| `make/*.blueprint.json` | Hand-written Make blueprints for those scenarios (starting point, **not import-tested**) |
| `src/ebaysocial/` | Tested Python reference of the same logic: eBay import and status rules, Sheet merge, Cloudinary URLs, captions, scheduler, Buffer client |
| `samples/sample-run.md` | Output of a full offline run: import, ticks, a cancel after ticking, a day of posting with a pause and a TikTok outage |
| `samples/output/` | The rendered images and the final Sheet tabs from that run |
| `docs/costs.md` | Monthly running cost estimate |
| `tests/` | 29 unit tests |

## Run it

```bash
pip install pillow
PYTHONPATH=src python -m ebaysocial demo        # writes samples/sample-run.md and samples/output/
PYTHONPATH=src python -m unittest discover -s tests
```

## Rules the system follows

* **No duplicates:** Items rows are keyed by eBay line item id; posts are logged per (line item, network). Re-running an import or the publisher changes nothing that's already done.
* **No cancelled sales:** an order that is cancelled or refunded before it's imported never enters the Sheet. One that gets a cancel request after you ticked it has its tick cleared and is skipped.
* **Your choices stay:** a re-import never unticks an item you ticked (unless the sale was cancelled) and never overwrites captions or images.
* **Price stays for the reveal:** the AI caption is rejected if it gives away the sold price.
* **One broken network doesn't stop the queue:** a failed network is retried on the next run; after 3 failures it's logged as skipped and the next item goes out on time.

## What was and wasn't tested

Tested: all the logic above, with recorded eBay-style responses and a stand-in for Buffer (29 tests, plus the offline run in `samples/`).
Not tested: live eBay, Cloudinary, OpenAI or Buffer accounts, and importing the blueprints into Make.com. API field names follow eBay's and Buffer's published docs.
