# JobBot: Discord alerts for tech internships and new-grad jobs

[![Tests](https://github.com/harmanpreet-sagar/canadian-jobs-discord-bot/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/harmanpreet-sagar/canadian-jobs-discord-bot/actions/workflows/tests.yml)

## 1. What it does

Every 5–15 minutes JobBot checks public company job boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, iCIMS, and the Amazon, Microsoft, Google, Apple, Netflix and IBM career sites) and community job lists (SimplifyJobs on GitHub, plus a Canadian internship list).
It keeps tech internship/co-op and new-grad roles in **Canada**, the **US** and the **UK**. US roles are kept only if the posting doesn't say "no visa sponsorship". UK roles are kept unless they need UK citizenship or a security clearance, since Canadians can work there on a Youth Mobility visa without a sponsor.
Each new job is posted once to Discord through webhooks: internships go to one channel and new-grad roles to another, and each post pings a role. An optional third channel gets status messages.
An optional `/jobbot` command lists recently posted jobs on demand, filtered by country, role and number of days.
It costs nothing to run. Host it on your own Windows 11 PC or on an Oracle Cloud Always Free VM.

---

## 2. Discord setup

You need **Manage Server** permission on the server. Your own private server is fine.

1. **Create the channels.** Make `#internships` and `#new-grad`. Optionally make `#bot-status` too.
2. **Create a webhook in each channel.**
   1. Hover the channel → ⚙ **Edit Channel** → **Integrations** → **Webhooks** → **New Webhook**.
   2. Give it a name (e.g. "JobBot") and click **Copy Webhook URL**.
   3. Paste the URL somewhere safe for now. You'll put it in `.env` in step 3.
   4. Anyone who has this URL can post to the channel, so treat it like a password.
3. **Create the roles to ping.** Go to **Server Settings** → **Roles** → **Create Role**. Make `internship-alerts` and `newgrad-alerts`.
4. **Make each role mentionable.** In the role's settings, turn on **"Allow anyone to @mention this role"**. If you skip this, webhooks can't ping the role: the post still appears but nobody gets notified.
5. **Get the role IDs.**
   1. Go to **User Settings** → **Advanced** → turn on **Developer Mode**.
   2. Go to **Server Settings** → **Roles**, right-click each role → **Copy Role ID**.
   3. Write the IDs down for step 3.
6. **Let friends pick their own roles (optional, keep it simple).** Use **Server Settings** → **Onboarding** and add a question such as "Which alerts do you want?" that assigns the roles. A reaction-role bot you already use works too. Or just assign the roles by hand.
7. **The `/jobbot` command (optional).** Webhooks can only post, so the command needs a bot account:
   1. Go to <https://discord.com/developers/applications> → **New Application**, name it (e.g. "JobBot").
   2. Open **Bot** → **Reset Token** → copy the token. It's a password: it goes in `.env` as `DISCORD_BOT_TOKEN=` and nowhere else.
   3. Open **OAuth2** → **URL Generator**, tick **bot** and **applications.commands** (no bot permissions needed), open the generated link and add the bot to your server.
   4. Restart JobBot. The log shows "Slash command ready", and typing `/jobbot` in any channel shows the options:
      `country` (Canada / USA / UK), `days` (1–30, default 3) and `role` (Internship / New grad). Leave any out to include everything.
   5. The reply is visible only to the person who ran the command. It lists jobs the bot has posted since the command was set up, newest first (up to 50).

---

## 3. Configure

All of these files are in the project folder, the one that contains `config.yaml`.

### 3.1 `.env` (secrets)

Copy `.env.example` to `.env` and fill in the webhook URLs:

```
WEBHOOK_INTERNSHIPS=https://discord.com/api/webhooks/...
WEBHOOK_NEWGRAD=https://discord.com/api/webhooks/...
WEBHOOK_STATUS=https://discord.com/api/webhooks/...   # optional; leave empty to disable
```

Never commit `.env` or share it.

### 3.2 `config.yaml` (settings)

| Key | What it does |
| --- | --- |
| `countries` | Countries to keep: `[CA, US, UK]`. Remove one to stop posting its jobs. |
| `channels.internship.role_id` | Role ID pinged on internship posts. Blank = no ping. |
| `channels.newgrad.role_id` | Role ID pinged on new-grad posts. Blank = no ping. |
| `intervals` | Minutes between checks, per platform (e.g. `greenhouse: 5`, `workday: 15`). |
| `backfill_days` | When a company is seen for the first time, also post jobs from the last N days. `0` = post nothing old. |
| `max_age_days` | Ignore postings older than this many days (set to 7). |
| `summary_hour` | Hour of the day (24h, local time) for the daily summary in the status channel. |
| `filters.extra_role_keywords` | Extra words that make a title count as a tech role (e.g. `firmware`, `quant`). |
| `filters.extra_exclude_keywords` | Extra non-tech words that reject a title, unless the title is clearly tech (e.g. "Marketing Data Analyst" still passes). |
| `filters.exclude_title_keywords` | Words that reject a posting if they appear in the title (e.g. `senior`, `manager`). |
| `us_sponsorship` | How US and UK roles are handled when the posting mentions visa sponsorship. See the comments in the file. |

Put role IDs in quotes so YAML keeps them exactly, e.g. `role_id: "123456789012345678"`.

### 3.3 `companies.yaml` (which job boards to check)

There's one line per company:

```yaml
- {name: Stripe, platform: greenhouse, slug: stripe}
- {name: Palantir, platform: lever, slug: palantir}
- {name: Ramp, platform: ashby, slug: ramp}
- {name: Bosch, platform: smartrecruiters, slug: BoschGroup}
- {name: NVIDIA, platform: workday, tenant: nvidia, host: wd5, site: NVIDIAExternalCareerSite}
- {name: SimplifyJobs New Grad, platform: github, category: newgrad, url: "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"}
- {name: Amazon, platform: amazon}
```

Big Tech entries take only a name and platform: `amazon`, `microsoft`, `google`, `apple`, `netflix` or `ibm`.
Meta, Tesla and Uber block automated reading; their jobs still arrive through the community lists.
To pause a source without deleting it, add `disabled: true` to its line.

### 3.4 Adding a company

1. Open the company's careers page and click into any job.
2. Look at the address bar. It tells you the platform and the slug:

| URL looks like | platform | what to copy |
| --- | --- | --- |
| `boards.greenhouse.io/<slug>` or `job-boards.greenhouse.io/<slug>` | `greenhouse` | `slug` |
| `jobs.lever.co/<slug>` | `lever` | `slug` |
| `jobs.ashbyhq.com/<slug>` | `ashby` | `slug` |
| `jobs.smartrecruiters.com/<CompanyId>` | `smartrecruiters` | `slug: <CompanyId>` (keep the capital letters) |
| `<tenant>.<wdN>.myworkdayjobs.com/<site>` (sometimes with `/en-US/` before `<site>`) | `workday` | `tenant`, `host: wdN`, `site` |
| `<something>.icims.com/jobs/...` | `icims` | `host` (the whole domain, e.g. `careers-acme.icims.com`) |

Example: `https://acme.wd3.myworkdayjobs.com/en-US/AcmeCareers/job/...` becomes
`- {name: Acme, platform: workday, tenant: acme, host: wd3, site: AcmeCareers}`.

1. Some companies embed the board in their own site (e.g. `acme.com/careers?gh_jid=123`). For those, right-click a job link and copy its address, or view the page source and search for `greenhouse`, `lever`, `ashby`, `myworkdayjobs` or `icims`.
2. Add the line to `companies.yaml`. Check it with `python -m jobbot --dry-run --once` (see step 4), then restart the bot.

---

## 4. First run on Windows

1. **Install Python 3.11 or newer** from <https://www.python.org/downloads/>. On the first installer screen, tick **"Add python.exe to PATH"**.
2. **Open PowerShell in the project folder.** In File Explorer, open the folder, then click the address bar, type `powershell` and press Enter.
3. **Create the virtual environment and install the dependencies:**

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

   If PowerShell says running scripts is disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, answer `Y`, and try again.
4. **Test without posting anything:**

   ```powershell
   python -m jobbot --dry-run --once
   ```

   This runs one check cycle and prints the jobs from the last day that match, so you can see what the bot finds before it posts anything. It uses a throwaway database, so it never affects what the real run posts. A full cycle takes a few minutes (Workday and Microsoft are slow). Errors about a single company are fine for now (see Troubleshooting).
5. **Real run:**

   ```powershell
   python -m jobbot
   ```

   On the first run the bot records the jobs that are already open **without posting them**, so the channels don't get flooded. After that, only new postings show up. Press `Ctrl+C` to stop.

The bot creates `jobbot.db` next to `config.yaml`. This file remembers what has already been posted. If you delete it, the bot starts fresh and silently re-records existing jobs.

---

## 5. Keep it running on Windows

The bot only runs while the PC is on and you're logged in.

1. **Register the start-up task** (run once, from the project folder; no admin needed):

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\deploy\install-task.ps1 -StartNow
   ```

   This creates a Task Scheduler task called **JobBot**. It starts `deploy\start-jobbot.ps1` hidden every time you log on.
   - The start script runs the bot and restarts it 30 seconds after any crash.
   - Output is appended to `logs\jobbot.log`.
   - Task Scheduler also retries the task every minute if it fails.
   - Running the install command again is safe; it just updates the task.
2. **Keep the PC from sleeping.** Go to **Settings** → **System** → **Power & battery** → **Screen and sleep**. Set **"When plugged in, put my device to sleep after"** to **Never**. Turning off the screen is fine. On a laptop, also keep it plugged in and set the lid-close action to "Do nothing" (Control Panel → Power Options → "Choose what closing the lid does").
3. **Useful commands:**

   ```powershell
   Get-Content .\logs\jobbot.log -Tail 50 -Wait                   # watch the log
   Stop-ScheduledTask JobBot; Start-ScheduledTask JobBot           # restart (e.g. after editing config)
   powershell -ExecutionPolicy Bypass -File .\deploy\install-task.ps1 -Uninstall   # remove the task
   ```

   Don't also run `python -m jobbot` by hand while the task is running. Two copies would post duplicates.

---

## 6. Oracle Cloud Always Free (runs 24/7)

Use this if you don't want to leave a PC on.

1. **Sign up** at <https://www.oracle.com/cloud/free/>.
   - Oracle asks for a card to verify your identity. **Always Free resources are not charged.**
   - Stay on the Free Tier. **Do not click "Upgrade to Pay As You Go"**, and only create resources marked **"Always Free-eligible"**.
   - Pick a home region near you. You can't change it later.
2. **Create the VM.** Go to **Menu** → **Compute** → **Instances** → **Create instance**.
   1. **Image:** Canonical **Ubuntu** (22.04 or 24.04).
   2. **Shape:** **Ampere** → `VM.Standard.A1.Flex` with **1 OCPU and 6 GB** memory. If Ampere capacity is unavailable in your region, use **AMD** → `VM.Standard.E2.1.Micro`. Both are Always Free.
   3. **Networking:** keep the defaults (a public IP is needed so you can SSH in).
   4. **SSH keys:** choose **Generate a key pair** and **download the private key** (e.g. `jobbot.key`), or upload your own public key.
   5. Click **Create**. When the instance is running, copy its **Public IP address**.
3. **SSH in** from PowerShell on your PC:

   ```powershell
   ssh -i C:\path\to\jobbot.key ubuntu@<PUBLIC_IP>
   ```

   If SSH complains the key is too open, fix its permissions with `icacls C:\path\to\jobbot.key /inheritance:r /grant:r "$($env:USERNAME):R"`.
4. **Install the basics** (on the VM):

   ```bash
   sudo apt-get update && sudo apt-get install -y python3-venv git
   ```

5. **Copy the project to the VM** as `/home/ubuntu/jobbot`. Use either option:
   - **Git** (if the project is in a repo): `git clone <your-repo-url> ~/jobbot`
   - **scp** from your PC: open PowerShell in the folder *containing* the project folder and run:

     ```powershell
     scp -i C:\path\to\jobbot.key -r .\jobbot ubuntu@<PUBLIC_IP>:/home/ubuntu/
     ```

     Leave out `.venv`, `logs` and `jobbot.db` if you can (delete or move them first). The VM builds its own `.venv`, and a copied `jobbot.db` just carries over what's already been posted.
6. **Create `.env` on the VM** (if you didn't copy it):

   ```bash
   cd ~/jobbot && cp .env.example .env && nano .env     # paste webhook URLs, Ctrl+O Enter, Ctrl+X
   ```

7. **Run the setup script.** It installs the packages, creates `.venv`, installs the requirements, and installs and enables the systemd service:

   ```bash
   bash ~/jobbot/deploy/setup-oracle.sh
   ```

   It's safe to run again at any time. The service (`deploy/jobbot.service`) starts at boot and restarts the bot 30 seconds after any crash.
   To test first, stop the service with `sudo systemctl stop jobbot` and run:

   ```bash
   cd ~/jobbot && .venv/bin/python -m jobbot --dry-run --once
   ```

8. **Day-to-day commands:**

   ```bash
   journalctl -u jobbot -f              # live logs (Ctrl+C to stop watching)
   journalctl -u jobbot --since today   # today's logs
   sudo systemctl restart jobbot        # restart, e.g. after editing config.yaml/companies.yaml
   sudo systemctl status jobbot         # is it running?
   sudo systemctl stop jobbot           # stop
   ```

9. **Updating the code:**
   - **git:** `cd ~/jobbot && git pull`
   - **scp:** re-copy the changed files.

   Then run:

   ```bash
   bash ~/jobbot/deploy/setup-oracle.sh    # picks up new requirements and restarts
   ```

**No firewall changes are needed.** The bot only makes outbound requests and doesn't listen on any port, so you don't need to open anything in Oracle's security lists or in `iptables`.

Oracle may reclaim Always Free instances that sit almost completely idle for a long time. The bot's regular checks normally keep it active. Check your Oracle email now and then.

---

## 7. Tuning

- **Reading the dry-run output.** `python -m jobbot --dry-run --once` prints each job that passed the filters: category (internship/new grad), company, title, location, sponsorship status and link, for jobs from the last day. It doesn't post anything or mark anything as posted.
  - Real jobs missing? Add words to `filters.extra_role_keywords`, or check that the company is in `companies.yaml`.
  - Junk showing up? Add words to `filters.exclude_title_keywords` (title only) or `filters.extra_exclude_keywords` (non-tech words, overridden by clearly tech titles).
- **Adjusting keywords.** Edit `config.yaml`, run the dry run again, and repeat until the list looks right. Then restart the bot (Windows: restart the task; Oracle: `sudo systemctl restart jobbot`).
- **Adding or removing companies.** Edit `companies.yaml` (see 3.4) and restart. A newly added company is seeded silently, or with the last `backfill_days` of jobs. Removing a line just stops checking that company.
- **Check frequency.** Raise `intervals` if you see rate-limit errors. Don't go below 5 minutes.
- **Status channel** (only if `WEBHOOK_STATUS` is set):
  - a **startup message** each time the bot starts,
  - a **daily summary** of how many jobs were posted and which sources were checked,
  - an **alert when a source keeps failing**, e.g. a company moved to a different job board.

---

## 8. Troubleshooting

| Problem | Cause and fix |
| --- | --- |
| **Nothing gets posted** | Expected at first. The first sighting of every company is recorded silently. Posts appear when *new* jobs are published. To see something right away, set `backfill_days: 3`, delete `jobbot.db`, and restart. Also run `--dry-run --once` to confirm that jobs match. |
| **Post appears but the role isn't pinged** | The role isn't mentionable (turn on "Allow anyone to @mention this role"), or `role_id` is wrong or unquoted. Copy the ID again with Developer Mode. |
| **One company keeps failing** | It probably changed platforms or its slug changed. Find the current board (see 3.4) and update or remove its line in `companies.yaml`. |
| **Too many posts** | Tighten the filters: add words to `exclude_title_keywords` (e.g. `senior`, `staff`, `principal`, `manager`) and remove broad `extra_role_keywords`. |
| **Webhook error 401 or 404** | The webhook was deleted or regenerated. Create a new one (step 2) and update the URL in `.env`, then restart. |
| **"rate limited, retrying next cycle" in the log** | A job site (usually Workday) asked the bot to slow down. The bot pauses that Workday server cluster for 20 minutes and tries again; it doesn't count as a failure or trigger an alert. If it happens every cycle, raise `intervals.workday`. |
| **Webhook error 429** | Discord rate limit. The bot waits and retries. If it happens a lot, raise `intervals`. |
| **Duplicate posts** | Two copies of the bot are running (e.g. the scheduled task plus a manual run, or the PC and the VM). Run only one. |
| **Windows: task runs but nothing happens** | Read `logs\jobbot.log`. Check that `.venv` exists in the project folder (step 4). |

---

## 9. Tests

From the project folder, with the virtual environment active:

```powershell
pip install pytest
python -m pytest tests                # filters, duplicate memory, config files (offline, seconds)
python tests/live_sources.py          # job board fetchers against live sites
python tests/live_bigtech.py          # Big Tech career sites (Microsoft alone takes ~2.5 min)
```

The offline tests also run automatically on GitHub (**Actions** tab) for every push to `main` and every pull request, on Python 3.10 and 3.12. They include a check of `config.yaml` and `companies.yaml`, so a typo such as a missing `slug` or an unknown platform shows up as a failed run. The live checks don't run there, since they hit real job sites.

---

## 10. Ground rules

- The bot reads only **public job listing feeds and career-site APIs**, the same data the companies' own careers pages load. It needs no logins or accounts.
- **LinkedIn and Indeed are not scraped.** Their terms of service forbid it. Find a company's own board instead and add it to `companies.yaml`.
- **Keep request intervals reasonable** (the defaults of 5–15 minutes are fine). Hammering a company's job board helps nobody and can get your IP blocked.
- The server is private and for personal use. Don't repost the alerts publicly or commercially.
