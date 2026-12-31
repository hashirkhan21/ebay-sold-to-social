"""Publishing through Buffer (one Buffer channel per network).

Buffer's API (https://developers.buffer.com) is GraphQL at https://api.buffer.com.
Images are first stored in Buffer from a public URL, then attached to createPost by
asset id. The Cloudinary URLs from images.py are public, so they can be passed as is.

Not run against a live Buffer account: field names follow Buffer's published examples.
"""
from __future__ import annotations

import json
import time
import urllib.request

API = "https://api.buffer.com"
UPLOAD_FROM_URL = "https://uploads.buffer.com/uploads/url"

CREATE_POST = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id dueAt } }
    ... on MutationError { message }
  }
}"""


class BufferError(RuntimeError):
    pass


class BufferClient:
    def __init__(self, api_key: str, send=None, sleep=time.sleep):
        self.api_key = api_key
        self.send = send or self._send
        self.sleep = sleep

    def _send(self, url, body):  # pragma: no cover - network
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    def upload_image(self, url: str) -> str:
        res = self.send(UPLOAD_FROM_URL, {"url": url})
        asset = res.get("asset", res)
        wait = 5
        while asset.get("status") == "processing":  # Buffer's guide: 5s, doubling, max 60s
            self.sleep(wait)
            wait = min(wait * 2, 60)
            q = self.send(API, {"query": "query($id: ID!){ asset(id: $id){ id status } }",
                                "variables": {"id": asset["id"]}})
            asset = q["data"]["asset"]
        if asset.get("status") not in (None, "ready"):
            raise BufferError(f"image upload {asset.get('status')}: {url}")
        return asset["id"]

    def create_post(self, channel_id: str, text: str, image_urls: list[str], due_at: str | None = None) -> str:
        assets = [{"image": {"id": self.upload_image(u)}} for u in image_urls]
        payload = {"text": text, "channelId": channel_id, "schedulingType": "automatic", "assets": assets}
        if due_at:
            payload.update(mode="customScheduled", dueAt=due_at)
        else:
            payload.update(mode="addToQueue")
        res = self.send(API, {"query": CREATE_POST, "variables": {"input": payload}})
        out = (res.get("data") or {}).get("createPost") or {}
        if "post" not in out:
            raise BufferError(out.get("message") or json.dumps(res)[:300])
        return out["post"]["id"]


class FakeBuffer:
    """Stand-in used by the demo and tests. Can be told to fail a network."""

    def __init__(self, fail_networks: set[str] | None = None):
        self.posts: list[dict] = []
        self.fail_networks = fail_networks or set()

    def create_post(self, channel_id: str, text: str, image_urls: list[str], due_at: str | None = None) -> str:
        if channel_id in self.fail_networks:
            raise BufferError(f"{channel_id}: simulated outage")
        post_id = f"fake-{len(self.posts) + 1}"
        self.posts.append({"id": post_id, "channel": channel_id, "text": text,
                           "images": list(image_urls), "due_at": due_at})
        return post_id
