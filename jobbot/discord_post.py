"""Post jobs to Discord through webhooks (no bot account needed)."""

from __future__ import annotations

import asyncio
import logging

import aiohttp

from .models import Job

log = logging.getLogger("jobbot")

COLORS = {"internship": 0x2ECC71, "newgrad": 0x3498DB}
FLAGS = {"CA": "🇨🇦", "US": "🇺🇸", "UK": "🇬🇧"}
SPONSOR_LABEL = {"yes": "Sponsors visas", "unknown": "Sponsorship unknown"}
SOURCE_LABEL = {
    "greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workday": "Workday",
    "smartrecruiters": "SmartRecruiters", "github": "Community list (SimplifyJobs)",
}


def build_embed(job: Job, sponsorship: str | None) -> dict:
    locs = job.locations[:3]
    loc_text = "; ".join(locs) + (f" (+{len(job.locations) - 3} more)" if len(job.locations) > 3 else "")
    fields = [
        {"name": "Company", "value": job.company[:1024], "inline": True},
        {"name": "Location", "value": f"{FLAGS.get(job.country, '')} {loc_text}".strip()[:1024] or "—", "inline": True},
    ]
    if job.term:
        fields.append({"name": "Term", "value": job.term, "inline": True})
    if job.country == "US" and sponsorship in SPONSOR_LABEL:
        fields.append({"name": "Sponsorship", "value": SPONSOR_LABEL[sponsorship], "inline": True})
    if job.posted_at:
        fields.append({"name": "Posted", "value": f"<t:{int(job.posted_at.timestamp())}:R>", "inline": True})
    return {
        "title": job.title[:256],
        "url": job.url,
        "color": COLORS.get(job.category, 0x95A5A6),
        "fields": fields,
        "footer": {"text": f"via {job.extra.get('via') or SOURCE_LABEL.get(job.source, job.source.title())}"},
    }


class Poster:
    """Sends messages one at a time per webhook and respects Discord rate limits."""

    def __init__(self, session: aiohttp.ClientSession, channels: dict, dry_run: bool = False):
        # channels: {"internship": {"webhook": url, "role_id": "123"}, "newgrad": {...}, "status": {...}}
        self.session = session
        self.channels = channels
        self.dry_run = dry_run
        self.lock = asyncio.Lock()

    async def _send(self, webhook: str, payload: dict) -> bool:
        """Send one message. Returns False (never raises) if Discord can't be reached or
        refuses it, so one bad post can't stop the rest of a batch."""
        for attempt in range(5):
            try:
                async with self.session.post(webhook, json=payload, params={"wait": "true"},
                                             timeout=aiohttp.ClientTimeout(total=30)) as r:
                    if r.status == 429:
                        data = await r.json(content_type=None)
                        await asyncio.sleep(float(data.get("retry_after", 1)) + 0.25)
                        continue
                    if r.status >= 400:
                        log.error("Webhook error %s: %s", r.status, (await r.text())[:300])
                        return False
                    # Stay well under the 5 requests / 2 s webhook limit.
                    await asyncio.sleep(0.5)
                    return True
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                # Connection dropped, timed out or a garbled reply: wait a little and try again.
                log.warning("Couldn't reach Discord (attempt %d of 5): %s", attempt + 1, e or type(e).__name__)
                await asyncio.sleep(2 * (attempt + 1))
        return False

    async def post_job(self, job: Job, sponsorship: str | None) -> bool:
        ch = self.channels.get(job.category) or {}
        embed = build_embed(job, sponsorship)
        if self.dry_run or not ch.get("webhook"):
            log.info("[dry run] %s | %s | %s | %s | %s | %s", job.category, job.company, job.title,
                     "; ".join(job.locations[:2]), sponsorship or "", job.url)
            return True
        payload = {"embeds": [embed], "allowed_mentions": {"parse": []}}
        role = str(ch.get("role_id") or "").strip()
        if role:
            payload["content"] = f"<@&{role}>"
            payload["allowed_mentions"] = {"roles": [role]}
        async with self.lock:
            return await self._send(ch["webhook"], payload)

    async def post_status(self, text: str):
        ch = self.channels.get("status") or {}
        log.info("[status] %s", text)
        if self.dry_run or not ch.get("webhook"):
            return
        async with self.lock:
            await self._send(ch["webhook"], {"content": text[:2000], "allowed_mentions": {"parse": []}})
