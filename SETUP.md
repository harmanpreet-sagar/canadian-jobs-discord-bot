# JobBot setup and operations

How to install, configure, run and maintain JobBot. For what the bot does and how it works, see the [README](README.md).

1. [Discord setup](#1-discord-setup)
2. [Configure](#2-configure)
3. [Run on Windows](#3-run-on-windows)
4. [Run on Oracle Cloud (24/7, free)](#4-run-on-oracle-cloud-247-free)
5. [Tuning](#5-tuning)
6. [Troubleshooting](#6-troubleshooting)

Run the bot in **one place only**: your PC *or* the VM. Each copy has its own memory, so two copies post every job twice.

---

## 1. Discord setup

You need **Manage Server** permission on the server. Your own private server is fine.

1. **Create the channels.** Make `#internships` and `#new-grad`. Optionally make `#bot-status` too.
2. **Create a webhook in each channel.**
   1. Hover the channel → ⚙ **Edit Channel** → **Integrations** → **Webhooks** → **New Webhook**.
   2. Give it a name (e.g. "JobBot") and click **Copy Webhook URL**.
   3. Keep the URL somewhere safe for now; it goes in `.env` in section 2.
   4. Anyone who has this URL can post to the channel, so treat it like a password.
3. **Create the roles to ping.** Go to **Server Settings** → **Roles** → **Create Role**. Make `internship-alerts` and `newgrad-alerts`.
4. **Make each role mentionable.** In the role's settings, turn on **"Allow anyone to @mention this role"**. Without this the post still appears, but nobody gets notified.
5. **Get the role IDs.**
   1. Go to **User Settings** → **Advanced** → turn on **Developer Mode**.
   2. Go to **Server Settings** → **Roles**, right-click each role → **Copy Role ID**.
6. **Let friends pick their own roles (optional).** Use **Server Settings** → **Onboarding** and add a question such as "Which alerts do you want?" that assigns the roles. Or just assign the roles by hand.
7. **The `/jobbot` command (optional).** Webhooks can only post, so the command needs a bot account. Keep the webhooks: they still post the jobs.
   1. Go to <https://discord.com/developers/applications> → **New Application**, and name it (e.g. "JobBot"). The description and tags are optional.
   2. Open **Bot** → **Reset Token** → copy the token. Discord shows it only once. It's a password: it goes in `.env` as `DISCORD_BOT_TOKEN=` and nowhere else.
   3. Open **OAuth2** → **URL Generator**, tick **bot** and **applications.commands** (no bot permissions are needed), and copy the generated URL.
   4. Open that URL in your browser, choose your server, click **Continue**, then **Authorize**. The bot appears in the member list, offline until JobBot starts with the token.
   5. Restart JobBot. The log shows "Slash command ready in 1 server(s)" and the bot shows as online. Type `/jobbot` in any channel to use it.

---

## 2. Configure

All of these files are in the project folder, the one that contains `config.yaml`.

### 2.1 `.env` (secrets)

Copy `.env.example` to `.env` and fill it in:

```text
WEBHOOK_INTERNSHIPS=https://discord.com/api/webhooks/...
WEBHOOK_NEWGRAD=https://discord.com/api/webhooks/...
WEBHOOK_STATUS=https://discord.com/api/webhooks/...   # optional; leave empty to disable
DISCORD_BOT_TOKEN=...                                  # optional; enables /jobbot
```

Write each value right after the `=`, with no spaces or quotes. Never commit `.env` or share it.

To test the webhooks from PowerShell, run this from the project folder. Each channel should get a "Webhook works" message:

```powershell
Get-Content .env | Where-Object { $_ -match '^WEBHOOK_\w+=https' } | ForEach-Object { $name, $url = $_ -split '=', 2; Invoke-RestMethod -Method Post -Uri $url.Trim() -ContentType "application/json" -Body (@{content = "Webhook works: $name"} | ConvertTo-Json); "Sent to $name" }
```

### 2.2 `config.yaml` (settings)

| Key | What it does |
| --- | --- |
| `countries` | Countries to keep: `[CA, US, UK]`. Remove one to stop posting its jobs. |
| `channels.internship.role_id` | Role ID pinged on internship posts. Blank = no ping. |
| `channels.newgrad.role_id` | Role ID pinged on new-grad posts. Blank = no ping. |
| `intervals` | Minutes between checks, per platform (e.g. `greenhouse: 5`, `workday: 60`). Minimum 5. |
| `concurrency` | How many sources of one platform are checked at once (Workday: per server cluster). |
| `backfill_days` | When a company is seen for the first time, also post its jobs from the last N days. `0` = post nothing old. |
| `max_age_days` | Ignore postings older than this many days (set to 7). |
| `summary_hour` | Hour of the day (24h, local time) for the daily summary in the status channel. |
| `filters.extra_role_keywords` | Extra words that make a title count as a tech role (e.g. `firmware`, `quant`). |
| `filters.extra_exclude_keywords` | Extra non-tech words that reject a title, unless the title is clearly tech (e.g. "Marketing Data Analyst" still passes). |
| `filters.exclude_title_keywords` | Words that reject a posting if they appear in the title (e.g. `senior`, `manager`). |
| `us_sponsorship` | `drop_no` (default) drops US jobs that rule out sponsorship and UK jobs that need citizenship or clearance. `off` posts them all. |

Put role IDs in quotes so YAML keeps them exactly, e.g. `role_id: "123456789012345678"`.

### 2.3 `companies.yaml` (which sources to check)

There's one line per source:

```yaml
- {name: Stripe, platform: greenhouse, slug: stripe}
- {name: Palantir, platform: lever, slug: palantir}
- {name: Ramp, platform: ashby, slug: ramp}
- {name: Bosch, platform: smartrecruiters, slug: BoschGroup}
- {name: NVIDIA, platform: workday, tenant: nvidia, host: wd5, site: NVIDIAExternalCareerSite}
- {name: Mackenzie Investments, platform: icims, host: careersen-mackenzieinvestments.icims.com}
- {name: SimplifyJobs New Grad, platform: github, category: newgrad, url: "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"}
- {name: Amazon, platform: amazon}
```

- **Big Tech entries** take only a name and platform: `amazon`, `microsoft`, `google`, `apple`, `netflix` or `ibm`.
- **To pause a source** without deleting it, add `disabled: true` to its line.

### 2.4 Adding a company

1. Open the company's careers page and click into any job.
2. Look at the address bar. It tells you the platform and what to copy:

| URL looks like | platform | what to copy |
| --- | --- | --- |
| `boards.greenhouse.io/<slug>` or `job-boards.greenhouse.io/<slug>` | `greenhouse` | `slug` |
| `jobs.lever.co/<slug>` | `lever` | `slug` |
| `jobs.ashbyhq.com/<slug>` | `ashby` | `slug` |
| `jobs.smartrecruiters.com/<CompanyId>` | `smartrecruiters` | `slug: <CompanyId>` (keep the capital letters) |
| `<tenant>.<wdN>.myworkdayjobs.com/<site>` (sometimes with `/en-US/` before `<site>`) | `workday` | `tenant`, `host: wdN`, `site` |
| `<something>.icims.com/jobs/...` | `icims` | `host` (the whole domain, e.g. `careers-acme.icims.com`) |

   For example, `https://acme.wd3.myworkdayjobs.com/en-US/AcmeCareers/job/...` becomes
   `- {name: Acme, platform: workday, tenant: acme, host: wd3, site: AcmeCareers}`.

   Some companies embed the board in their own site (e.g. `acme.com/careers?gh_jid=123`). For those, right-click a job link and copy its address, or view the page source and search for `greenhouse`, `lever`, `ashby`, `myworkdayjobs` or `icims`.
3. Add the line to `companies.yaml`.
4. Check it with `python -m jobbot --dry-run --once`, then restart the bot. A new company is recorded silently on its first check.

---

## 3. Run on Windows

### 3.1 First run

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

   This runs one check cycle and prints the jobs from the last day that match. It uses a throwaway database, so it never affects what the real run posts. A full cycle takes a few minutes; Workday and Microsoft are the slow ones. Errors about a single company are fine for now (see Troubleshooting).
5. **Real run:**

   ```powershell
   python -m jobbot
   ```

   On the first run the bot records the jobs that are already open **without posting them**. After that, only new postings show up. Press `Ctrl+C` to stop.

The bot creates `jobbot.db` next to `config.yaml`. This file remembers what has already been checked and posted. If you delete it, the bot starts fresh and silently re-records existing jobs.

### 3.2 Keep it running

The bot only runs while the PC is on and you're logged in.

1. **Register the start-up task.** Run this once, from the project folder; no admin rights are needed:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\deploy\install-task.ps1 -StartNow
   ```

   This creates a Task Scheduler task called **JobBot**, which starts `deploy\start-jobbot.ps1` hidden every time you log on.
   - The start script runs the bot and restarts it 30 seconds after any crash.
   - Output is appended to `logs\jobbot.log`.
   - Running the install command again is safe; it just updates the task.
2. **Keep the PC from sleeping.** Go to **Settings** → **System** → **Power & battery** → **Screen and sleep**, and set **"When plugged in, put my device to sleep after"** to **Never**. On a laptop, also keep it plugged in and set the lid-close action to "Do nothing".
3. **Useful commands:**

   ```powershell
   Get-Content .\logs\jobbot.log -Tail 50 -Wait                   # watch the log
   Stop-ScheduledTask JobBot; Start-ScheduledTask JobBot           # restart (e.g. after editing config)
   powershell -ExecutionPolicy Bypass -File .\deploy\install-task.ps1 -Uninstall   # remove the task
   ```

---

## 4. Run on Oracle Cloud (24/7, free)

### 4.1 Create the VM

1. **Sign up** at <https://www.oracle.com/cloud/free/>.
   - Oracle asks for a card to verify your identity. **Always Free resources are not charged.**
   - **Do not click "Upgrade to Pay As You Go"**, and only create resources marked **"Always Free-eligible"**.
   - Pick your home region carefully (e.g. Toronto or Montreal); it can't be changed later.
2. **Go to Menu → Compute → Instances → Create instance.**
   1. **Image:** Canonical **Ubuntu 24.04**.
   2. **Shape:** Ampere `VM.Standard.A1.Flex` (1 OCPU, 6 GB). If it fails with **"Out of capacity"** (common, and Toronto and Montreal have only one availability domain), use **Change shape** → **Virtual machine** → **Specialty and previous generation** → `VM.Standard.E2.1.Micro`. Both are Always Free, and the Micro's 1 GB of memory is enough with swap (step 4.2).
   3. **Networking:** on a new account, choose **Create new virtual cloud network** and **Create new public subnet**, and keep the defaults. Turn on **"Automatically assign public IPv4 address"** if you can. If the switch is greyed out, create the VM anyway and add the address afterwards (step 4).
   4. **SSH keys:** choose **Generate a key pair for me** and download **both** keys. The private key can't be downloaded again.
   5. **Boot volume:** keep the default. The cost estimate may show about $2.85/month for it, but it isn't charged: Always Free includes 200 GB of block storage.
   6. Click **Create**.
3. **Wait until the instance shows Running.**
4. **If it has no public IP:** open the instance → **Networking** (or **Attached VNICs**) → the primary VNIC → **IPv4 addresses** → **⋮** on the private IP → **Edit** → **Ephemeral public IP** → **Update**.
5. **Copy the public IP address** from the instance page.
6. **SSH in** from PowerShell on your PC:

   ```powershell
   ssh -i "C:\path\to\ssh-key.key" ubuntu@<PUBLIC_IP>
   ```

   If SSH complains that the key's permissions are too open, run this once, then try again:

   ```powershell
   icacls "C:\path\to\ssh-key.key" /inheritance:r /grant:r "$($env:USERNAME):R"
   ```

### 4.2 Install the bot

Run these on the VM, in order.

1. **Add 2 GB of swap.** This is a safety net for the 1 GB Micro VM; it isn't needed on A1:

   ```bash
   sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

2. **Download the code** to `~/jobbot`. The setup script and service expect that path:

   ```bash
   sudo apt-get update && sudo apt-get install -y git
   git clone https://github.com/harmanpreet-sagar/canadian-jobs-discord-bot.git ~/jobbot
   ```

3. **Create `.env`:**

   ```bash
   cd ~/jobbot && cp .env.example .env && nano .env
   ```

   Paste in the values, then save with Ctrl+O, Enter, Ctrl+X.
4. **Run the setup script.** It installs Python, creates `.venv`, installs the requirements, and installs and starts the systemd service:

   ```bash
   bash ~/jobbot/deploy/setup-oracle.sh
   ```

   It's safe to run again at any time. The service starts at boot and restarts the bot 30 seconds after any crash.
5. **Set the VM's timezone**, so the daily summary arrives at your local `summary_hour`:

   ```bash
   sudo timedatectl set-timezone America/Toronto && sudo systemctl restart jobbot
   ```

**No firewall changes are needed.** The bot only makes outbound connections, including the `/jobbot` bot.

### 4.3 Day-to-day

```bash
sudo systemctl status jobbot --no-pager   # is it running?
journalctl -u jobbot -f                   # live log (Ctrl+C stops watching; the bot keeps running)
journalctl -u jobbot --since "1 hour ago" # recent log
sudo systemctl restart jobbot             # after editing config.yaml, companies.yaml or .env
```

**Updating the code** after pushing changes from your PC:

```bash
cd ~/jobbot && git pull && bash deploy/setup-oracle.sh
```

The setup script also installs any new requirements, so use it rather than a plain restart whenever `requirements.txt` changed. If in doubt, use it anyway.

Oracle may reclaim Always Free instances that sit almost completely idle for a long time. The bot's regular checks normally keep it active, but check your Oracle email now and then.

---

## 5. Tuning

- **Reading the dry-run output.** `python -m jobbot --dry-run --once` prints each job that passed the filters: category, company, title, location, sponsorship status and link, for jobs from the last day. It doesn't post or remember anything.
  - Real jobs missing? Add words to `filters.extra_role_keywords`, or check that the company is in `companies.yaml`.
  - Junk showing up? Add words to `filters.exclude_title_keywords` (checked against the title only) or `filters.extra_exclude_keywords` (non-tech words, overridden by clearly tech titles).
- **Adjusting keywords.** Edit `config.yaml`, run the dry run again, and repeat until the list looks right. Then restart the bot.
- **Adding or removing companies.** Edit `companies.yaml` (see 2.4) and restart. Removing a line just stops checking that company.
- **Check frequency.** Raise `intervals` for a platform if its log keeps saying "rate limited". Workday is set to 60 minutes because it throttles cloud servers hard. Don't go below 5 minutes for anything.

---

## 6. Troubleshooting

| Problem | Cause and fix |
| --- | --- |
| **Nothing gets posted** | Expected at first: the first sighting of every company is recorded silently, and posts appear when *new* jobs are published. To see something right away, set `backfill_days: 3`, delete `jobbot.db` and restart. Also run `--dry-run --once` to confirm that jobs match. |
| **Post appears but the role isn't pinged** | The role isn't mentionable (turn on "Allow anyone to @mention this role"), or `role_id` is wrong or unquoted. |
| **"has failed 5 checks in a row" in `#bot-status`** | That source is really broken, usually because the company moved to a different job platform or renamed its site. Find its current board (see 2.4) and update or remove its line. |
| **"rate limited, retrying next cycle" in the log** | A site asked the bot to slow down. This is normal now and then, and it never triggers alerts. If it happens every cycle, raise that platform's `intervals`. Frequent restarts make it worse, since each restart starts a fresh burst of checks. |
| **`/jobbot` doesn't appear** | Check the log for "Slash command ready". "discord.py isn't installed": run `deploy/setup-oracle.sh` (or `pip install -r requirements.txt`). "Token was rejected": reset the token in the Developer Portal and paste it into `.env` again. Also check that the bot was added with the `applications.commands` scope. |
| **`/jobbot` says "No matching jobs"** | It only lists jobs posted since the command was set up. Try more days or leave out the filters. |
| **Too many posts** | Tighten the filters: add words to `exclude_title_keywords` (e.g. `senior`, `staff`, `principal`) and remove broad `extra_role_keywords`. |
| **Webhook error 401 or 404** | The webhook was deleted or regenerated. Create a new one (section 1) and update `.env`, then restart. |
| **Webhook error 429** | Discord rate limit. The bot waits and retries. |
| **Duplicate posts** | Two copies of the bot are running (e.g. the PC and the VM, or the scheduled task plus a manual run). Run only one. |
| **`ModuleNotFoundError`** | Dependencies aren't installed in the environment the bot uses. Run `deploy/setup-oracle.sh` on the VM, or `pip install -r requirements.txt` in the activated `.venv` on Windows. |
| **Windows: task runs but nothing happens** | Read `logs\jobbot.log`, and check that `.venv` exists in the project folder (see 3.1). |
