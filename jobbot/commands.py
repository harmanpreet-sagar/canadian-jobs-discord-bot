"""The /jobbot slash command: list recent matching jobs on demand, whether or not
they were posted in a channel (e.g. jobs a source already had when the bot first saw it).

Posting uses webhooks, which can't receive commands, so this part logs in as a real
Discord bot (DISCORD_BOT_TOKEN in .env). It reads from the same database the posting
loop writes to, and replies privately to whoever ran the command.

    /jobbot country:Canada days:3 role:Internship
"""

from __future__ import annotations

import logging
import time

import discord
from discord import app_commands

from .store import Store

log = logging.getLogger("jobbot.commands")

MAX_JOBS = 50            # most jobs shown in one reply
MAX_EMBED_TEXT = 3900    # one embed per message; Discord allows 4096 per embed, 6000 per message
CATEGORY_NAMES = {"internship": "Internships", "newgrad": "New grad"}
COUNTRY_NAMES = {"CA": "Canada", "US": "USA", "UK": "UK"}


def _age(job_date: float) -> str:
    hours = (time.time() - job_date) / 3600
    if hours < 1:
        return "just now"
    return f"{hours:.0f}h ago" if hours < 24 else f"{hours / 24:.0f}d ago"


def format_jobs(jobs: list[dict], heading: str) -> list[discord.Embed]:
    """Pack jobs into as few embeds as possible; each embed is sent as its own message."""
    if not jobs:
        return [discord.Embed(title=heading, description="No matching jobs in that time.")]
    shown = jobs[:MAX_JOBS]
    embeds, text = [], ""
    for job in shown:
        place = job["locations"].split(" · ")[0] if job["locations"] else COUNTRY_NAMES.get(job["country"], "")
        extra = " · no sponsorship info" if job["country"] == "US" and job["sponsorship"] == "unknown" else ""
        block = (f"**{job['company']}**: [{job['title'][:150]}]({job['url']})\n"
                 f"{CATEGORY_NAMES.get(job['category'], '')} · {place} · {_age(job['job_date'])}{extra}\n\n")
        if len(text) + len(block) > MAX_EMBED_TEXT:
            embeds.append(discord.Embed(description=text))
            text = ""
        text += block
    embeds.append(discord.Embed(description=text))
    embeds[0].title = heading
    note = f"Showing the newest {MAX_JOBS} of {len(jobs)}. Use fewer days to narrow it down." \
        if len(jobs) > MAX_JOBS else f"{len(jobs)} job{'s' if len(jobs) != 1 else ''}"
    embeds[-1].set_footer(text=note)
    return embeds


def build_client(store: Store) -> discord.Client:
    # Slash commands need no privileged intents; "guilds" lets us register them per server.
    client = discord.Client(intents=discord.Intents(guilds=True))
    tree = app_commands.CommandTree(client)

    @tree.command(name="jobbot", description="Show recent internships and new grad jobs, posted in the channels or not")
    @app_commands.describe(country="Which country (default: all)",
                           days="How many days back (default: 3)",
                           role="Internships, new grad, or both (default: both)")
    @app_commands.choices(
        country=[app_commands.Choice(name="Canada", value="CA"),
                 app_commands.Choice(name="USA", value="US"),
                 app_commands.Choice(name="UK", value="UK")],
        role=[app_commands.Choice(name="Internship", value="internship"),
              app_commands.Choice(name="New grad", value="newgrad")],
    )
    async def jobbot(interaction: discord.Interaction,
                     country: app_commands.Choice[str] | None = None,
                     days: app_commands.Range[int, 1, 30] = 3,
                     role: app_commands.Choice[str] | None = None):
        jobs = store.recent_posts(days, country.value if country else None, role.value if role else None)
        heading = " · ".join([
            CATEGORY_NAMES.get(role.value, "") if role else "Internships and new grad",
            country.name if country else "Canada, USA and UK",
            f"last {days} day{'s' if days != 1 else ''}",
        ])
        # ephemeral: only the person who ran the command sees the reply.
        first, *rest = format_jobs(jobs, heading)
        await interaction.response.send_message(embed=first, ephemeral=True)
        for embed in rest:
            await interaction.followup.send(embed=embed, ephemeral=True)

    @client.event
    async def on_ready():
        # Registering per server makes the command appear immediately
        # (global registration can take up to an hour).
        for guild in client.guilds:
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
        log.info("Slash command ready in %d server(s) as %s", len(client.guilds), client.user)

    return client


async def run_commands(store: Store, token: str):
    """Keep the command bot connected. A bad token is logged, not fatal: posting carries on."""
    client = build_client(store)
    try:
        await client.start(token)
    except discord.LoginFailure:
        log.error("DISCORD_BOT_TOKEN was rejected; the /jobbot command is off. Posting continues.")
    except Exception:
        log.exception("The /jobbot command bot stopped; posting continues.")
    finally:
        if not client.is_closed():
            await client.close()
