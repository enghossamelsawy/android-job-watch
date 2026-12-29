# Android Job Watch

Get a **Telegram message** (and optionally an email) as soon as a **new Android job** appears in
Germany, Austria or Switzerland. It reads companies' own career pages, German job boards, LinkedIn and
Indeed, and your job-alert emails. It runs free on GitHub, with no server and no app to install.

Example message:

```
🤖 2 Android job(s):

• NavVis: Senior Software Engineer Android (Kotlin) (F/M/D)
  📍 Munich Hybrid (NavVis GmbH)
  🔗 https://job-boards.eu.greenhouse.io/navvis/jobs/4835172101

• Doit: Android Developer - AI Finance Agent
  📍 Germany (remote) · Austria (remote)
  🔗 https://jobs.ashbyhq.com/doit/a9b9b284-...
```

Not looking for Android? Change the words in `config.json` (for example to "iOS" or "data engineer") and it works the same way.

## How it works (simple version)

1. `config.json` lists where to look and what you are looking for.
2. Every 2 hours (08:00-19:00 Berlin time), GitHub runs `jobwatch.py`.
3. The script downloads the current jobs from every source.
4. It keeps only jobs that match your filters (for example "android" in the title, in Germany).
5. It compares them with `seen_jobs.json`. Any job not in that file is **new**, so you get a message.
6. It saves the list, so you never get the same job twice.

The first run only saves what is open today and sends nothing. After that, you only hear about new jobs.
(To see everything that is open right now, use the "Send me ALL matching jobs" box, see Step 4.)

---

## Use it yourself (about 20 minutes)

### Step 1: Make your own copy
Click **"Use this template" → "Create a new repository"** at the top of this page (or **Fork**).
Your copy can be **private**. Your copy starts fresh: it does not inherit anyone else's job history.

### Step 2: Create a Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. You get a **bot token**.
2. Open your new bot, press **Start**, and send it any message (for example "hi").
   A bot can only message you after you have done this once.
3. Get your **chat id**: open **@userinfobot** in Telegram and press Start. It replies with your **Id**.

Keep the token secret: anyone who has it can control your bot.

### Step 3: Add the secrets to your copy
In your repository: **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from BotFather |
| `TELEGRAM_CHAT_ID` | your chat id |

Secrets are never shown in the code or the logs, even in a public repo.

**Optional, for LinkedIn / StepStone / Indeed / XING alert emails:** also add `GMAIL_USER` and `GMAIL_APP_PASSWORD`
(see "Turn on LinkedIn / StepStone / Indeed / XING" below).

### Step 4: Test it
Go to **Actions → Android Job Watch → Run workflow**.
- Tick **"Send me ALL matching jobs that are open right now"** to get the current list on Telegram right away.
  This is the quickest way to check that your bot works.
- A normal run (box not ticked) only sends **new** jobs.

If GitHub asks you to enable Actions in your copy, click to enable them.

### Step 5: Make it run on time with cron-job.org (recommended)
The workflow has its own GitHub schedule, but GitHub often starts scheduled runs late or not at all,
especially in new repos. A free service, **cron-job.org**, can press "Run workflow" for you on time instead.

**5a. Create a GitHub token that can only start this workflow**
1. Open https://github.com/settings/personal-access-tokens/new
2. **Token name:** `job watch trigger`. **Expiration:** 1 year (or no expiration).
3. **Repository access:** "Only select repositories", then pick your copy of this repo.
4. **Permissions → Repository permissions → Actions:** "Read and write".
5. **Generate token** and copy it with the copy button. It starts with `github_pat_`.

**5b. Create the job on cron-job.org**
1. Sign up at https://console.cron-job.org/signup and click **Create cronjob**.
2. **URL** (put your GitHub user name and your repo name in it):
   ```
   https://api.github.com/repos/YOUR_USER/YOUR_REPO/actions/workflows/jobwatch.yml/dispatches
   ```
3. **Execution schedule → Custom**, time zone **Europe/Berlin**. In the "Crontab expression" field, enter:
   ```
   0 8,10,12,14,16,18 * * *
   ```
   (every day at 8, 10, 12, 14, 16 and 18 o'clock; use `* * 1-5` at the end instead of `* * *` for weekdays only).
   Check that "Next executions" shows only full hours, not every 15 minutes.
4. **Advanced** tab: **Request method** `POST`. **Headers**:

   | Key | Value |
   |---|---|
   | `Authorization` | `Bearer github_pat_...` (the word Bearer, one space, then your token) |
   | `Accept` | `application/vnd.github+json` |
   | `Content-Type` | `application/json` |

   **Request body:** `{"ref":"main"}`
5. **Create**, then **Test run**. **204 No Content** means it worked.
   - **401**: the token is wrong. Check for a missing "Bearer ", a double `github_pat_`, or a cut-off token.
   - **403**: the token doesn't have "Actions: Read and write".
   - **404**: the URL is wrong, or the token doesn't include this repo.

Runs started by cron-job.org show up as **"Manually run by <you>"** in the Actions tab, because they use your token. That's expected.
Remember to renew the token before it expires (GitHub emails you a reminder).

---

## Match score, Applied tracking and cover letters (optional)

Each job can come as its own Telegram message:

```
🆕 NavVis: Senior Software Engineer Android (Kotlin) (F/M/D)
📍 Munich Hybrid (NavVis GmbH)
⭐ 85% match · Android, Kotlin, Jetpack Compose, Coroutines, Hilt
  📚 new for you: jenkins
🔗 https://job-boards.eu.greenhouse.io/navvis/jobs/4835172101
[✅ Applied] [❌ Not for me]
[📝 Cover letter]
```

- **Match score:** the bot opens the job page and checks it against the skills in `match_profile` in `config.json`
  (each skill has points; edit them to match your CV). It also warns when **fluent German** is asked, and shows
  **"new for you"** for tools you haven't used yet. All levels count the same (junior, mid, senior).
  "(title only)" means the job page couldn't be read, so only the title was scored.
- **✅ Applied / ❌ Not for me:** tap a button and the message updates. Send **/applied** to the bot for your list,
  **/list** for unanswered jobs from the last 7 days, **/stats** for your numbers.
- **📝 Cover letter:** with an Anthropic API key, the bot writes a draft for that job, following the `cover_letter` rules
  in `config.json`. Without a key, it sends a short request you can paste into Claude.

Your Applied list is saved **encrypted** in `tracker.enc`, so it stays private even in a public repo.

### Setup
1. Add the secret **`TRACKER_KEY`**: any long random text (30+ characters, for example from a password generator).
   Keep it the same later. A new key means the old list can't be read any more.
2. Optional, for cover letters written by the bot:
   - **`ANTHROPIC_API_KEY`**: an API key from https://console.anthropic.com (paid per use, a few cents per letter).
   - **`MY_CV`**: your CV as plain text (paste the whole text into the secret).
3. Optional, so button taps are answered within ~10 minutes (otherwise at the next 2-hour run): create a **second**
   cron-job.org job like in Step 5, but with
   - schedule: `*/10 8-20 * * *` (every 10 minutes, 08:00-20:59)
   - request body: `{"ref":"main","inputs":{"mode":"inbox"}}`

   These quick runs only read your button taps (about 20 seconds each) and never look for jobs.
4. Optional: in Telegram, send **@BotFather** `/setcommands`, choose your bot, and paste
   ```
   applied - Jobs you applied to
   list - Unanswered jobs from the last 7 days
   stats - Your numbers
   ```
   Then the commands appear as a menu in your bot chat.

Without `TRACKER_KEY` everything still works as before: one message with the list of new jobs (now with match scores).

## Where the jobs come from

| Source | How | Setup needed |
|---|---|---|
| **Company career pages** (`companies` in config) | Reads each company's hiring tool directly. Fastest. | none |
| **Arbeitnow** (`job_boards`) | Free public feed of German jobs, refreshed every hour. | none |
| **Bundesagentur für Arbeit** (`job_boards`) | Germany's official job search (Jobbörse), searched for "Android". | none |
| **LinkedIn + Indeed + Google Jobs search via [JobSpy](https://github.com/speedyapply/JobSpy)** (`job_boards`, type `jobspy`) | Searches LinkedIn, Indeed and Google Jobs (which also collects StepStone, XING and many company pages) for "Android" in Germany, Austria and Switzerland on every run, without logging in. Those sites sometimes block it; then that run just skips it. Note: LinkedIn's and Indeed's terms don't allow automated searching. To turn it off, set `"enabled": false` on the `jobspy` entry in `config.json`. | none |
| **Remote boards: Remotive, Remote OK, Himalayas** (`job_boards`) | Remote jobs. Only those open to Germany, Austria, Switzerland, Europe or worldwide pass the filter. | none |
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

On every run, the bot reads the alert emails from the last 2 days (read-only, so they stay unread),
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
| **company**`.recruitee.com/...` | `recruitee` | `company` |
| `apply.workable.com/`**company**`/...` | `workable` | `company` |
| **company**`.teamtailor.com/...` | `teamtailor` | `company` |
| `company.wd3.myworkdayjobs.com/`**Site**`/...` | `workday` | the whole address up to the site name, e.g. `https://zeissgroup.wd3.myworkdayjobs.com/External` |

Example:
```json
{ "name": "Some Startup", "ats": "personio", "slug": "somestartup" }
```

If the link goes to the company's own website, or to SAP SuccessFactors or JOIN, this script
can't read it yet. Skip that company or check it by hand.

To test a slug quickly, open the feed in your browser, for example
`https://boards-api.greenhouse.io/v1/boards/n26/jobs`. If you see a list of jobs, the slug is correct.

## Change what you are looking for

Edit `filters` in `config.json`. Upper and lower case don't matter:
- `title_must_have_any`: the title needs at least one of these words (for example "android").
- `title_must_not_have`: the job is skipped if the title has any of these **whole words**
  (so "intern" blocks "Android Intern" but not "International Payments").
- `location_must_have_any`: the location needs at least one of these (countries and cities).
  A location that only says "Remote", with no country, is also accepted. "Vietnam (remote)" is not.
  Use `[]` to accept any location.

## When it runs

With cron-job.org (Step 5): exactly at the times you set there.

The workflow also has its own GitHub schedule as a backup: every 2 hours from 08:00 to 19:00 Berlin time.
The first step of the workflow checks the Berlin time, so winter and summer time are handled automatically.
Runs outside those time slots finish in a few seconds and skip everything. That's normal.
To change those hours, edit the line `[ $HOUR -ge 8 ] && [ $HOUR -le 18 ] && [ $((HOUR % 2)) -eq 0 ]`
in `.github/workflows/jobwatch.yml`.

If both run (cron-job.org and GitHub's schedule), you still get each job only once.

## Run the tests

```
python -m unittest discover tests
```
The tests use sample data, so they work without internet.

## License

MIT, see [LICENSE](LICENSE). Use it, change it, share it.
