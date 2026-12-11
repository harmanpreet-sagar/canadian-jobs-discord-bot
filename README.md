<p align="center">
  <img src="discord_moose_1024.png" alt="JobBot logo: a moose in a graduation cap with a laptop" width="180">
</p>

# JobBot: Discord alerts for tech internships and new-grad jobs

[![Tests](https://github.com/harmanpreet-sagar/canadian-jobs-discord-bot/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/harmanpreet-sagar/canadian-jobs-discord-bot/actions/workflows/tests.yml)

JobBot watches public job boards and posts new **tech internship/co-op and new-grad roles** in **Canada**, the **US** and the **UK** to a private Discord server, usually within minutes of them being published.

To install and run it, see **[SETUP.md](SETUP.md)**. The project's website is **<https://jobbot-ca.vercel.app>**. Its source lives in [`site/`](site/): plain HTML and CSS, deployed on Vercel with `site` as the project's root directory.

---

## 1. What it does

- **Checks about 250 sources** every 5–60 minutes: company job boards, Big Tech career sites and community job lists.
- **Keeps only entry-level tech roles:** internships, co-ops and new-grad positions in software, data, hardware, IT, product, project management, UX, business analysis and tech consulting.
- **Keeps only recent jobs:** postings older than 7 days are skipped.
- **Screens for visas** from a Canadian citizen's point of view (see [Filtering](#4-filtering)).
- **Posts each job once**, even when it appears on several sources: internships to one channel and new-grad roles to another, each post pinging a role.
- **Reports on itself** in an optional status channel: a start-up message, a daily summary and an alert when a source keeps failing.
- **Answers `/jobbot`**, an optional slash command that lists recently posted jobs by country, role and number of days.
- **Costs nothing to run**, on a Windows PC or an Oracle Cloud Always Free VM.

---

## 2. How it works

JobBot is one Python process built on `asyncio` and `aiohttp`, with a SQLite database (`jobbot.db`) for its memory.

- **One loop per platform** checks all of that platform's sources, then waits for its interval (5 minutes for most job boards, 60 for Workday).
- **For each new job**, the cheapest checks run first:
  1. Does the title look entry level, and is the role in scope?
  2. If the listing lacks a location or date, fetch the job's own page.
  3. Which country is it in, and which category (internship or new grad)?
  4. Was it posted in the last 7 days?
  5. US: does the posting rule out visa sponsorship? UK: does it need citizenship or a clearance?
  6. Was the same job already posted from another source?
- **Jobs that pass** are posted oldest first. Every job checked is remembered, so nothing is evaluated or posted twice.
- **The first time a source is checked**, its existing jobs are recorded without posting, so adding a company never floods the channels.
- **When a site asks the bot to slow down** (HTTP 429), the bot backs off and tries again next cycle. For Workday it pauses that whole server cluster for 20 minutes. Rate limits are not counted as failures and never trigger alerts.

---

## 3. Sources

| Kind | Platforms | Count |
| --- | --- | --- |
| Company job boards | Greenhouse 70, Ashby 47, Lever 13, SmartRecruiters 4, Workday 71, iCIMS 40 | 245 |
| Big Tech career sites | Amazon, Microsoft, Google, Apple, Netflix, IBM | 6 |
| Community lists | SimplifyJobs New Grad, SimplifyJobs Internships, Frogg Canadian internships | 3 |

- **Company boards** are listed one per line in `companies.yaml`. They include the big Canadian banks and insurers, NVIDIA, Salesforce, Stripe, Databricks, Kinaxis, Mackenzie Investments and many more. Each platform has its own fetcher in `jobbot/sources/`.
- **The community lists** catch companies whose career sites the bot can't read, such as Shopify, Meta, Tesla and Uber.

Only public data is read: the same listings a visitor to the careers page sees. There are no logins, and no sites that forbid automated reading (see [Ground rules](#8-ground-rules)).

---

## 4. Filtering

- **Country.** Each location is parsed by its rightmost country, province or state ("Vancouver, WA" is in the US, "London, ON" is in Canada, bare "London" is in the UK). A job listed in several countries counts as Canadian first, then US, then UK.
- **Level.** The title must say intern, co-op, placement, new grad, graduate, early career or similar. Senior titles and people who *run* intern programmes are excluded.
- **Role.** The title needs a tech word. A specific tech word beats a non-tech one ("Marketing Data Analyst" is in), but generic words like "data" or "technology" don't on their own ("Investment Analyst" is out).
- **Visas.**
  - **Canada:** no check.
  - **US:** dropped if the posting says it won't sponsor a visa or needs US citizenship or a security clearance. Otherwise labelled "Sponsors visas" or "Sponsorship unknown". Community-list jobs have no description, so most US ones are "unknown".
  - **UK:** dropped only if it needs UK citizenship or a security clearance. Canadians can work there on a Youth Mobility visa without an employer sponsor.
- **Duplicates.** A job is skipped if one with the same company, title and first location, or the same apply link, was already posted.

The location parser agrees with SimplifyJobs' own labels on about 99% of more than 70,000 real location strings.

---

## 5. In Discord

**Channels**

| Channel | Gets |
| --- | --- |
| `#internships` | Internship and co-op posts, pinging the internship role |
| `#new-grad` | New-grad posts, pinging the new-grad role |
| `#bot-status` (optional) | "Job bot started", a daily summary, and an alert when a source fails 5 checks in a row |

Each post shows the title (linked to the posting), company, location with a country flag, term (e.g. Summer 2027), US sponsorship status and when it was posted.

**The `/jobbot` command**

```text
/jobbot country:Canada days:3 role:Internship
```

| Option | Choices | Default |
| --- | --- | --- |
| `country` | Canada, USA, UK | all three |
| `days` | 1–30 | 3 |
| `role` | Internship, New grad | both |

The reply is visible only to the person who ran the command, and lists up to 50 jobs, newest first. It covers jobs the bot has posted since the command was set up.

---

## 6. Project layout

```text
jobbot/
  app.py            main loop: checking sources, filtering, posting, alerts, daily summary
  filters.py        country, level, role and visa rules
  store.py          SQLite memory: seen jobs, posted jobs, source health
  discord_post.py   Discord embeds and webhook posting
  commands.py       the /jobbot slash command
  models.py         the Job record and HTTP helpers
  sources/          one fetcher per platform (greenhouse.py, workday.py, icims.py, ...)
config.yaml         settings: countries, role IDs, check intervals, filters
companies.yaml      the sources to check, one per line
deploy/             Windows Task Scheduler scripts, systemd service, Oracle setup script
tests/              offline tests (test_*.py) and live checks (live_*.py)
```

Settings live in `config.yaml` and `companies.yaml`, and secrets (webhook URLs, bot token) in `.env`. [SETUP.md](SETUP.md) explains each setting.

**Adding a platform** means adding one file to `jobbot/sources/`. It must define `NAME` and `async fetch(session, entry)`. Optionally it can also define `enrich(...)`, to fill in details from a job's page, and `rate_group(...)`, for sources that share a rate limit. New files are picked up automatically.

---

## 7. Tests

```powershell
pip install pytest
python -m pytest tests                # offline: filters, duplicates, config files, iCIMS parsing, rate limits, /jobbot
python tests/live_sources.py          # job board fetchers against the live sites
python tests/live_bigtech.py          # Big Tech career sites (Microsoft alone takes ~2.5 min)
python -m jobbot --dry-run --once     # one full check cycle, printing matches instead of posting
```

The offline tests run on GitHub Actions for every push to `main` and every pull request, on Python 3.10 and 3.12. They include a check of every line in `companies.yaml`, so a typo such as a missing `slug` or an unknown platform fails the run.

---

## 8. Ground rules

- The bot reads only **public job listing feeds and career-site APIs**, the same data the companies' own careers pages load. It needs no logins or accounts.
- **LinkedIn, Indeed and Glassdoor are not scraped**, since their terms forbid it. Sites that block automated reading (Meta, Tesla, Uber) are skipped too.
- **Request rates are kept polite:** intervals of 5 minutes or more, pauses between requests to the same site, and backing off when a site asks.
- The server is private and for personal use. Don't repost the alerts publicly or commercially.
