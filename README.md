# Android Job Watch

Checks company career pages every 2 hours (08:00-19:00) and sends you a **Telegram message** (or an email)
when a **new** Android job appears. It's free, runs on GitHub, and needs no server.

## How it works (simple version)

1. `config.json` lists the companies and what you are looking for.
2. Every 2 hours between 08:00 and 19:00, GitHub runs `jobwatch.py`.
3. The script downloads each company's job list from its hiring tool (Greenhouse, Lever, ...).
4. It keeps only jobs that match your filters (for example "android" in the title, Germany or remote).
5. It compares them with `seen_jobs.json`. Any job not in that file is **new**, so you get a message.
6. It saves the new list, so you never get the same job twice.

The first run only saves what is open today and sends nothing. After that, you only hear about new jobs.

---

## Setup (about 15 minutes)

### Step 1: Put the code on GitHub
1. Create a new repository on GitHub (it can be private).
2. Upload all the files from this folder, **including** the `.github` folder.

### Step 2: Create a Telegram bot (recommended, fastest alerts)
1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. You get a **bot token**.
2. Open your new bot and send it any message (for example "hi").
3. In a browser, open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`.
   Find `"chat":{"id": 123456789` in the response. That number is your **chat id**.

### Step 3: Add the secrets to GitHub
In your repository, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from BotFather |
| `TELEGRAM_CHAT_ID` | your chat id |

**Email instead (or as well)?** Add `GMAIL_USER` (your Gmail address) and `GMAIL_APP_PASSWORD`.
This must be a Google **app password**, not your normal password: Google Account → Security →
2-Step Verification → App passwords. If you want the email sent to a different address, also add `EMAIL_TO`.

### Step 4: Test it
Go to **Actions → Android Job Watch → Run workflow**.
- Run 1 saves the current jobs (no message).
- From then on, it runs every hour by itself.

To check that your Telegram setup works right away, you can run it once on your own computer with
`python jobwatch.py --alert-on-first-run` (delete `seen_jobs.json` first). This sends you every job
that matches today.

---

## Where the jobs come from

| Source | How | Setup needed |
|---|---|---|
| **Company career pages** (`companies` in config) | Reads each company's hiring tool directly. Fastest. | none |
| **Arbeitnow** (`job_boards`) | Free public feed of German jobs, refreshed every hour. | none |
| **Bundesagentur für Arbeit** (`job_boards`) | Germany's official job search (Jobbörse), searched for "Android". | none |
| **LinkedIn + Indeed search via JobSpy** (`job_boards`, type `jobspy`) | Searches LinkedIn and Indeed for "Android" in Germany, Austria and Switzerland every hour, without logging in. Those sites sometimes block it; then that run just skips it. | none |
| **LinkedIn, StepStone, Indeed, XING** (`email_alerts`) | These sites block scrapers, so the bot reads the **job-alert emails** they send you. | Gmail app password + job alerts on each site (see below) |

When you add a new source, the bot saves its current jobs quietly the first time.
You only get messages about jobs that appear **after** that, so a new source never floods you with old jobs.

### Turn on LinkedIn / StepStone / Indeed / XING

1. **Create job alerts on each site**, using your own search (for example "Android Developer", Germany):
   - LinkedIn: search jobs, then turn on **"Set alert"**. In the alert settings, choose **email** and **Daily**.
   - StepStone, Indeed, XING: search, then **"Save search / Job alert"** with email.
2. **Create a Gmail app password.** Google Account → Security → 2-Step Verification → **App passwords**.
   Create one called "job watch" and copy the 16 letters.
3. **Add 2 GitHub secrets:** `GMAIL_USER` (your Gmail address) and `GMAIL_APP_PASSWORD` (the 16 letters).

Every hour, the bot reads the alert emails from the last 2 days (read-only, so they stay unread),
takes out the job links, and sends you only the ones it hasn't sent before.
Those sites already filter the jobs with your alert settings, so the bot only removes titles you never want (intern, Werkstudent, ...).

Notes:
- The email alerts are only as fast as the emails. LinkedIn sends them about **once a day**, so these arrive later than the company career pages.
- Setting the Gmail secrets also turns on **email notifications**: new jobs come by email as well as on Telegram.
  To get Telegram only, set `"email_notifications": false` in `config.json`.
- To turn off a site, remove it from `"sites"` in `config.json`. To turn off all email reading, set `"enabled": false`.
- If a site changes its email links, that site may stop finding jobs. The Actions log shows `LinkedIn emails: X jobs checked` for each run, so you can check.

## Add more companies

Add a line to `companies` in `config.json`. You need two things: **which hiring tool** the company uses, and its **slug** (its short name inside that tool).

**How to find them:** open the company's careers page, click any job, and look at the link (or the "Apply" button link):

| The job link looks like | `ats` | `slug` |
|---|---|---|
| `job-boards.greenhouse.io/`**n26**`/jobs/...` or `boards.greenhouse.io/`**n26** | `greenhouse` | `n26` |
| `jobs.lever.co/`**company**`/...` | `lever` | `company` |
| `jobs.eu.lever.co/`**company**`/...` | `lever` (also add `"region": "eu"`) | `company` |
| `jobs.ashbyhq.com/`**company**`/...` | `ashby` | `company` |
| `jobs.smartrecruiters.com/`**Company**`/...` | `smartrecruiters` | `Company` (keep the capital letters) |
| **company**`.jobs.personio.de/...` | `personio` | `company` |

Example:
```json
{ "name": "Some Startup", "ats": "personio", "slug": "somestartup" }
```

If the link goes to the company's own website, or to Workday, SAP SuccessFactors or similar tools, this script
can't read it yet. Skip that company or check it by hand.

To test a slug quickly, open the feed in your browser, for example
`https://boards-api.greenhouse.io/v1/boards/n26/jobs`. If you see a list of jobs, the slug is correct.

## Change what you are looking for

Edit `filters` in `config.json`. All checks are case-insensitive "contains" checks:
- `title_must_have_any`: the title needs at least one of these words.
- `title_must_not_have`: the job is skipped if the title has any of these.
- `location_must_have_any`: the location needs at least one of these. Use `[]` to accept any location.

## When it runs

Automatically **every 2 hours from 08:00 to 19:00 Berlin time**: at about 08:23, 10:23, 12:23, 14:23, 16:23 and 18:23,
every day. Winter and summer time are handled automatically.

To change the hours, edit the line `[ $HOUR -ge 8 ] && [ $HOUR -le 18 ] && [ $((HOUR % 2)) -eq 0 ]`
in `.github/workflows/jobwatch.yml`. For example, remove `&& [ $((HOUR % 2)) -eq 0 ]` to run every hour.

In the **Actions** tab, automatic runs are labeled "Scheduled". Runs outside the time slots show up there too,
but finish in a few seconds and skip everything. That's normal. GitHub can start runs 5-15 minutes late.

## Run the tests

```
python -m unittest discover tests
```
The tests use sample data, so they work without internet.
