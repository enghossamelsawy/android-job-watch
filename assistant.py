"""
Personal assistant features for Android Job Watch
-------------------------------------------------
1. Match score   - how well each job fits your skills (config.json -> "match_profile")
2. Tracking      - Telegram buttons: Applied / Not for me / Cover letter, plus /applied /list /stats
3. Cover letters - written by Claude (if ANTHROPIC_API_KEY is set), else a ready request to paste into Claude

Your tracking list is stored ENCRYPTED in tracker.enc (the repo may be public).
It needs the secret TRACKER_KEY (any long random text). Without it, buttons are switched off.
"""

import base64
import hashlib
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TRACKER_FILE = os.path.join(HERE, "tracker.enc")


# ===========================================================================
# 1. Match score
# ===========================================================================

def html_to_text(raw):
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def fetch_job_text(url, http_get, limit=40000):
    """Download the job page and keep the readable text. Empty if the page can't be read
    (for example LinkedIn often hides the text from robots)."""
    if not url:
        return ""
    # LinkedIn email links (/comm/jobs/view/123) lead to a login page; the public page can be read
    url = re.sub(r"https?://(?:[a-z]+\.)?linkedin\.com/comm/jobs/view/(\d+).*", r"https://www.linkedin.com/jobs/view/\1", url)
    try:
        return html_to_text(http_get(url))[:limit]
    except Exception:
        return ""


def _found(pattern, text):
    """pattern like 'jetpack compose|compose' -> True if any part is in text (whole words)."""
    for part in pattern.split("|"):
        part = part.strip().lower()
        if part and re.search(rf"(?<![a-z0-9]){re.escape(part)}(?![a-z0-9])", text):
            return True
    return False


GERMAN_REQUIRED = [
    r"flie(ß|ss)end(e|en)? deutsch", r"deutsch.{0,25}flie(ß|ss)end", r"verhandlungssicher(e|es)? deutsch",
    r"deutsch.{0,25}verhandlungssicher", r"sehr gute deutschkenntnisse", r"fluent (in )?german",
    r"german.{0,20}\b(c1|c2|fluent|native)\b", r"deutsch.{0,20}\b(c1|c2)\b", r"business fluent german",
    r"german.{0,15}(is )?(a )?must",
]


def score_job(title, text, profile):
    """Returns (percent, matched skill names, warnings, new-for-you skills, based_on_text)."""
    title_l = (title or "").lower()
    body = f"{title_l} {(text or '').lower()}"
    skills = profile.get("skills", {})
    target = profile.get("target_points", 14)

    matched, points = [], 0
    for pattern, weight in skills.items():
        if _found(pattern, body):
            matched.append(pattern.split("|")[0])
            points += weight
    pct = min(100, round(100 * points / target)) if target else 0   # cap first, then adjust

    warnings = []
    # Every level is welcome (junior, mid, senior, or no level in the title): no penalty, just a note.
    if re.search(r"\b(junior|jr\.?|entry level|graduate)\b", title_l):
        warnings.append("junior role")

    if profile.get("warn_if_fluent_german", True) and any(re.search(p, body) for p in GERMAN_REQUIRED):
        pct -= 15
        warnings.append("fluent German asked")

    new_for_you = [p.split("|")[0] for p in profile.get("new_for_you", []) if _found(p, body)]
    based_on_text = len(text or "") > 300
    return max(0, min(100, pct)), matched, warnings, new_for_you, based_on_text


def add_scores(jobs, profile, http_get, max_pages=40):
    """Adds job['score'] etc. Downloads the job page for at most max_pages new jobs."""
    for i, j in enumerate(jobs):
        text = j.get("text") or (fetch_job_text(j.get("url"), http_get) if i < max_pages else "")
        j["text"] = text
        j["score"], j["matched"], j["warnings"], j["new_for_you"], j["score_from_text"] = \
            score_job(j["title"], text, profile)
    return sorted(jobs, key=lambda j: -j.get("score", 0))


def score_line(j):
    if "score" not in j:
        return ""
    stars = "⭐" if j["score"] >= 70 else ("✨" if j["score"] >= 45 else "▫️")
    skills = ", ".join(s.title() if s.islower() and len(s) > 3 else s for s in j["matched"][:5])
    line = f"{stars} {j['score']}% match" + (f" · {skills}" if skills else "")
    if not j.get("score_from_text"):
        line += " (title only)"
    extra = [("ℹ️ " if w == "junior role" else "⚠️ ") + w for w in j.get("warnings", [])] + ([f"📚 new for you: {', '.join(j['new_for_you'])}"]
                                                          if j.get("new_for_you") else [])
    return line + ("\n  " + " · ".join(extra) if extra else "")


# ===========================================================================
# 2. Tracker (encrypted file) and Telegram buttons
# ===========================================================================

def short_id(job_key):
    return hashlib.sha1(job_key.encode()).hexdigest()[:10]


def _fernet():
    secret = os.environ.get("TRACKER_KEY")
    if not secret:
        return None
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        print("ℹ️  Tracking off: the 'cryptography' package is missing (pip install cryptography).")
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def tracking_enabled():
    return bool(os.environ.get("TRACKER_KEY")) and _fernet() is not None


def load_tracker():
    empty = {"offset": 0, "jobs": {}}
    f = _fernet()
    if not f or not os.path.exists(TRACKER_FILE):
        return empty
    try:
        with open(TRACKER_FILE, "rb") as fh:
            return json.loads(f.decrypt(fh.read()).decode())
    except Exception as e:
        print(f"⚠️  Could not read tracker.enc ({type(e).__name__}). Is TRACKER_KEY the same as before?")
        return empty


def save_tracker(tracker, keep_days=120):
    f = _fernet()
    if not f:
        return
    cutoff = time.time() - keep_days * 86400
    # forget old jobs you never acted on; keep everything you applied to
    tracker["jobs"] = {h: j for h, j in tracker["jobs"].items()
                       if j.get("status") == "applied" or j.get("sent", 0) >= cutoff}
    for j in tracker["jobs"].values():
        j["text"] = (j.get("text") or "")[:6000]
    with open(TRACKER_FILE, "wb") as fh:
        fh.write(f.encrypt(json.dumps(tracker, ensure_ascii=False).encode()))


# --- Telegram helpers ------------------------------------------------------

def tg(method, **params):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return None
    body = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                   for k, v in params.items()}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/{method}", body, timeout=30) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"Telegram {method} failed: {e}")
        return None


def keyboard(h, status=None):
    if status == "applied":
        return {"inline_keyboard": [[{"text": "↩️ Undo", "callback_data": f"u:{h}"},
                                     {"text": "📝 Cover letter", "callback_data": f"c:{h}"}]]}
    if status == "skipped":
        return {"inline_keyboard": [[{"text": "↩️ Undo", "callback_data": f"u:{h}"}]]}
    return {"inline_keyboard": [[{"text": "✅ Applied", "callback_data": f"a:{h}"},
                                 {"text": "❌ Not for me", "callback_data": f"n:{h}"}],
                                [{"text": "📝 Cover letter", "callback_data": f"c:{h}"}]]}


def job_message(j, status=None, status_at=None):
    lines = [f"🆕 {j['company']}: {j['title']}"]
    if j.get("location"):
        lines.append(f"📍 {j['location']}")
    sl = score_line(j)
    if sl:
        lines.append(sl)
    lines.append(f"🔗 {j['url']}")
    if status == "applied":
        lines.append(f"\n✅ Applied on {time.strftime('%d.%m.%Y', time.localtime(status_at or time.time()))}")
    elif status == "skipped":
        lines.append("\n❌ Not for me")
    return "\n".join(lines)


def send_job_with_buttons(j, tracker):
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    h = short_id(j["key"])
    res = tg("sendMessage", chat_id=chat, text=job_message(j)[:4000],
             disable_web_page_preview="true", reply_markup=keyboard(h))
    msg_id = ((res or {}).get("result") or {}).get("message_id")
    tracker["jobs"][h] = {k: j.get(k) for k in ("key", "company", "title", "location", "url", "score",
                                                 "matched", "warnings", "new_for_you", "score_from_text", "text")}
    tracker["jobs"][h].update(sent=time.time(), status=None, message_id=msg_id)
    return msg_id is not None


# --- reading your button taps and commands --------------------------------

HELP = ("🤖 Commands:\n"
        "/applied – jobs you applied to\n"
        "/list – new jobs from the last 7 days you haven't answered yet\n"
        "/stats – your numbers\n"
        "Buttons under each job: ✅ Applied · ❌ Not for me · 📝 Cover letter\n"
        "(Button taps are handled on the bot's next quick run, within a few minutes.)")


def handle_updates(tracker, cover_letter_fn):
    """Reads new button taps and messages from Telegram and acts on them."""
    chat = str(os.environ.get("TELEGRAM_CHAT_ID", ""))
    res = tg("getUpdates", offset=tracker.get("offset", 0) + 1, timeout=0,
             allowed_updates=["message", "callback_query"])
    updates = (res or {}).get("result") or []
    done = 0
    for u in updates:
        tracker["offset"] = max(tracker.get("offset", 0), u["update_id"])
        if "callback_query" in u:
            q = u["callback_query"]
            if str(((q.get("message") or {}).get("chat") or {}).get("id")) != chat:
                continue                              # only you can use your bot
            tg("answerCallbackQuery", callback_query_id=q["id"], text="Got it ✔")
            action, _, h = (q.get("data") or "").partition(":")
            job = tracker["jobs"].get(h)
            if not job:
                tg("sendMessage", chat_id=chat, text="I don't remember this job any more (older than 120 days).")
                continue
            if action in ("a", "n", "u"):
                job["status"] = {"a": "applied", "n": "skipped", "u": None}[action]
                job["status_at"] = time.time()
                tg("editMessageText", chat_id=chat, message_id=q["message"]["message_id"],
                   text=job_message(job, job["status"], job["status_at"])[:4000],
                   disable_web_page_preview="true", reply_markup=keyboard(h, job["status"]))
            elif action == "c":
                tg("sendMessage", chat_id=chat, text=f"📝 Writing a cover letter for {job['company']}: {job['title']} …")
                cover_letter_fn(job)
            done += 1
        elif "message" in u:
            m = u["message"]
            if str(m.get("chat", {}).get("id")) != chat:
                continue
            cmd = (m.get("text") or "").strip().split()[0].lower() if m.get("text") else ""
            if cmd.startswith("/applied"):
                tg("sendMessage", chat_id=chat, text=applied_list(tracker), disable_web_page_preview="true")
            elif cmd.startswith("/list"):
                tg("sendMessage", chat_id=chat, text=open_list(tracker), disable_web_page_preview="true")
            elif cmd.startswith("/stats"):
                tg("sendMessage", chat_id=chat, text=stats(tracker))
            elif cmd.startswith("/"):
                tg("sendMessage", chat_id=chat, text=HELP)
            done += 1
    if updates:
        print(f"Telegram: handled {done} button taps/commands.")
    return done


def _date(ts):
    return time.strftime("%d.%m.", time.localtime(ts or 0))


def applied_list(tracker):
    jobs = sorted((j for j in tracker["jobs"].values() if j.get("status") == "applied"),
                  key=lambda j: -(j.get("status_at") or 0))
    if not jobs:
        return "You haven't marked any job as ✅ Applied yet."
    lines = [f"✅ You applied to {len(jobs)} job(s):", ""]
    for j in jobs[:40]:
        lines.append(f"• {_date(j.get('status_at'))} {j['company']}: {j['title']}\n  {j['url']}")
    return "\n".join(lines)[:4000]


def open_list(tracker, days=7):
    cutoff = time.time() - days * 86400
    jobs = sorted((j for j in tracker["jobs"].values() if not j.get("status") and j.get("sent", 0) >= cutoff),
                  key=lambda j: -(j.get("score") or 0))
    if not jobs:
        return f"No unanswered jobs from the last {days} days. 🎉"
    lines = [f"🗂 {len(jobs)} job(s) from the last {days} days, best match first:", ""]
    for j in jobs[:30]:
        lines.append(f"• {j.get('score', '?')}% {j['company']}: {j['title']}\n  {j['url']}")
    return "\n".join(lines)[:4000]


def stats(tracker):
    jobs = list(tracker["jobs"].values())
    week = time.time() - 7 * 86400
    applied = [j for j in jobs if j.get("status") == "applied"]
    return ("📊 Your numbers\n"
            f"Jobs sent (last 120 days): {len(jobs)}\n"
            f"New this week: {sum(1 for j in jobs if j.get('sent', 0) >= week)}\n"
            f"✅ Applied: {len(applied)} (this week: {sum(1 for j in applied if (j.get('status_at') or 0) >= week)})\n"
            f"❌ Not for me: {sum(1 for j in jobs if j.get('status') == 'skipped')}")


# ===========================================================================
# 3. Cover letters
# ===========================================================================

def cover_letter_prompt(job, cfg, cv_text):
    rules = "\n".join(f"- {r}" for r in cfg.get("rules", []))
    return (
        "Write a tailored one-page cover letter for the job below.\n\n"
        f"Rules (these override anything in the CV):\n{rules}\n\n"
        f"Job: {job['title']} at {job['company']} ({job.get('location') or 'location not given'})\n"
        f"Link: {job['url']}\n\nJob description:\n{(job.get('text') or '(not available, use the link)')[:6000]}\n\n"
        f"My CV:\n{cv_text}\n\n"
        "Return only the letter text, starting with the greeting."
    )


def ask_claude(prompt, model, api_key):
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps({"model": model, "max_tokens": 1800,
                         "messages": [{"role": "user", "content": prompt}]}).encode(),
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.loads(r.read().decode())
    return "".join(part.get("text", "") for part in data.get("content", []))


def make_cover_letter(job, cfg):
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    api_key, cv = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("MY_CV")
    if api_key and cv:
        try:
            letter = ask_claude(cover_letter_prompt(job, cfg, cv), cfg.get("model", "claude-sonnet-5-5"), api_key)
            for i in range(0, len(letter), 3900):            # Telegram: max ~4000 characters per message
                tg("sendMessage", chat_id=chat, text=letter[i:i + 3900])
            tg("sendMessage", chat_id=chat, text="✍️ Draft ready. Read it once before you send it.")
            return
        except Exception as e:
            tg("sendMessage", chat_id=chat, text=f"Claude couldn't write it this time ({type(e).__name__}). "
                                                 "Here is a request you can paste into Claude instead:")
    # No API key (or it failed): a short request for the Claude app, which has your cover-letter skill
    request = (f"Write a cover letter for this job with my cover letter skill:\n"
               f"{job['title']} at {job['company']}\n{job['url']}")
    tg("sendMessage", chat_id=chat,
       text="📋 Copy this into Claude:\n\n" + request +
            ("" if api_key else "\n\n(Tip: add the ANTHROPIC_API_KEY and MY_CV secrets and the bot writes it for you.)"))
