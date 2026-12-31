# Make.com build: three scenarios on the owner's accounts

All three run in the owner's Make.com organisation, write to the owner's Google Sheet,
use the owner's Cloudinary, OpenAI and Buffer accounts. Nothing runs on the freelancer's side.
The Python in `src/` is the tested reference for each scenario's logic; the
blueprints in `make/` are a starting point for the build.

> The blueprints are hand-written and have **not** been imported into a Make account.
> Module names and mappings may need re-picking on import. The logic they follow is
> the logic that the tests in `tests/` check.

## Google Sheet (the dashboard)

| Tab | What it holds | Who edits it |
|---|---|---|
| **Items** | one row per sold item: `publish` checkbox, status, title, sold price, sale date, photo, description, order and line item ids, the two image URLs, caption, posted time | the owner ticks `publish` on the Google Sheets phone app; everything else is filled in by Make |
| **PostLog** | one row per item per network that was posted, with Buffer's post id | Make only |
| **Errors** | a row per failed post attempt | Make only |
| **Settings** | `paused`, `interval_hours`, `networks`, `post_from_hour`, `post_until_hour`, `timezone`, brand name, handle and fixed hashtags | the owner, to pause or change the schedule |

A filter view "To review" on Items (status = ok, publish = unticked, newest first) makes it
a one-tap list on a phone.

## Scenario 1: Import eBay sales (daily at 6 AM, plus one manual run for 90 days)

Python reference: `ebay.fetch_orders`, `ebay.items_from_orders`, `ebay.add_listing_details`, `sheet.merge_items`.

1. **HTTP: Make an OAuth 2.0 request** to `GET https://api.ebay.com/sell/fulfillment/v1/order`
   with `filter=creationdate:[{{90 days ago}}..]` on the first run and `[{{2 days ago}}..]` daily,
   `limit=200`, repeating with `offset` until `total` is reached.
   OAuth connection uses the owner's eBay developer keys, scope `sell.fulfillment.readonly`.
2. **Iterator** over `orders[]`, then **Iterator** over `lineItems[]`.
3. **Set variable** `status`: `cancelled` if `cancelStatus.cancelState = CANCELED`,
   `pending_cancel` if `IN_PROGRESS`, `refunded` if `orderPaymentStatus = FULLY_REFUNDED`, else `ok`.
4. **Google Sheets: Search rows** in Items where `line_item_id` = the line item id.
5. **Router**
   * *Not found and status ok*: **HTTP** Trading API `GetItem` for `legacyItemId` (photo and description),
     **Cloudinary: Upload a resource** from the photo URL (public id `ebay/{{legacyItemId}}`),
     **Google Sheets: Add a row** with `publish` unticked.
   * *Found and status changed*: **Google Sheets: Update a row**: new status, and untick `publish` if not ok.
   * *Otherwise*: nothing (this is what keeps rows from duplicating).

## Scenario 2: Prepare ticked items (watch rows, every 15 min)

Python reference: `images.cloudinary_intro_url`, `images.cloudinary_reveal_url`, `captions.write_caption`.

1. **Google Sheets: Search rows** where `publish` = TRUE, `status` = ok and `caption` is empty.
2. **Set variables**: the intro and reveal Cloudinary URLs (text-overlay transformations on the
   uploaded photo, the owner's logo and the owner's reveal template; see `images.py` for the exact strings).
   Cloudinary renders them on first request and caches them, so there is no image server.
3. **OpenAI: Create a completion** with the prompt in `captions.py` (JSON output: text + hashtags,
   price not given away). An error handler falls back to the template caption.
4. **Google Sheets: Update a row** with both URLs and the caption JSON.

## Scenario 3: Publish (every 2 hours, 8 AM to 10 PM)

Python reference: `scheduler.run_once`, `buffer.BufferClient`.

1. **Google Sheets: Get range** Settings. **Filter**: stop if `paused` is TRUE or outside posting hours.
2. **Google Sheets: Search rows** Items: publish TRUE, status ok, both images and caption filled,
   `posted_at` empty, sorted by sale date, limit 1.
3. **Google Sheets: Search rows** PostLog for that line item, to know which networks are done.
4. **Iterator** over the networks in Settings, **Filter** out the ones already in PostLog.
5. **Buffer (HTTP to api.buffer.com)**: upload both image URLs, then `createPost` on that network's
   channel with the caption cut to the network's limits (Threads 500 chars and one tag,
   Instagram 30 tags). Both images go in one post, intro first, reveal second.
6. **Google Sheets: Add a row** to PostLog per network posted; on error, add to Errors and resume
   (after 3 errors for the same item and network, log it as skipped so the queue moves on).
7. **Google Sheets: Update a row**: `posted_at` once every network is in PostLog.

Running Scenario 3 every 15 minutes instead, with the interval check from `scheduler.why_not_now`,
also retries a failed network within 15 minutes without waiting for the next slot. That uses
more Make credits, so every 2 hours is the default.

## Accounts the owner needs

* eBay developer account (free) and a user token for the store
* Google account with the Sheet
* Make.com (Core plan: about 3,000 to 5,000 credits a month at this volume)
* Cloudinary (free plan covers this volume)
* OpenAI API key (captions cost well under $1 a month)
* Buffer Essentials with 4 channels; Instagram and TikTok must be business or creator accounts
  for automatic posting, Facebook must be a Page
