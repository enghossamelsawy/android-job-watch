"""Offline tests for match score, tracking buttons and cover letters.
Run with:  python -m unittest discover tests
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import assistant  # noqa: E402

CONFIG = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json")))
PROFILE = CONFIG["match_profile"]

GOOD_JOB_TEXT = """We are looking for a Senior Android Engineer. You build our app with Kotlin and Jetpack Compose,
using Clean Architecture, MVVM, Coroutines and Flow. Experience with Hilt, Room, Retrofit and unit tests
(MockK, Espresso). Bonus: Bluetooth Low Energy (BLE) and CI/CD with GitHub Actions. You mentor others."""


class ScoreTests(unittest.TestCase):
    def test_strong_match(self):
        pct, matched, warnings, new, from_text = assistant.score_job("Senior Android Engineer", GOOD_JOB_TEXT * 2, PROFILE)
        self.assertGreaterEqual(pct, 80)
        self.assertIn("kotlin", matched)
        self.assertIn("jetpack compose", matched)
        self.assertEqual(warnings, [])
        self.assertTrue(from_text)

    def test_fluent_german_and_kmp_are_flagged(self):
        text = GOOD_JOB_TEXT + " Fließende Deutschkenntnisse (C1) sind ein Muss. Experience with Kotlin Multiplatform (KMP)."
        pct, _, warnings, new, _ = assistant.score_job("Android Entwickler (m/w/d)", text * 2, PROFILE)
        self.assertIn("fluent German asked", warnings)
        self.assertIn("kotlin multiplatform", new)

    def test_every_level_scores_the_same(self):
        senior = assistant.score_job("Senior Android Engineer", GOOD_JOB_TEXT, PROFILE)
        junior = assistant.score_job("Junior Android Developer", GOOD_JOB_TEXT, PROFILE)
        plain = assistant.score_job("Android Developer", GOOD_JOB_TEXT, PROFILE)
        self.assertEqual(senior[0], junior[0])
        self.assertEqual(senior[0], plain[0])
        self.assertIn("junior role", junior[2])                 # just a note, no penalty

    def test_title_only_when_page_unreadable(self):
        pct, matched, _, _, from_text = assistant.score_job("Android Developer", "", PROFILE)
        self.assertFalse(from_text)
        self.assertIn("android", matched)

    def test_flow_does_not_match_workflow(self):
        _, matched, _, _, _ = assistant.score_job("Developer", "We love a good workflow and workflows.", PROFILE)
        self.assertNotIn("coroutines", matched)

    def test_score_line(self):
        j = {"score": 85, "matched": ["kotlin", "jetpack compose", "android"], "warnings": ["fluent German asked"],
             "new_for_you": ["kotlin multiplatform"], "score_from_text": True}
        line = assistant.score_line(j)
        self.assertIn("⭐ 85% match", line)
        self.assertIn("Kotlin", line)
        self.assertIn("⚠️ fluent German asked", line)
        self.assertIn("📚 new for you: kotlin multiplatform", line)

    def test_html_to_text(self):
        self.assertEqual(assistant.html_to_text("<p>Kotlin &amp; <b>Compose</b></p><script>x()</script>"), "Kotlin & Compose")


class FakeTelegram:
    def __init__(self, updates=None):
        self.calls, self.updates, self.next_id = [], updates or [], 100

    def __call__(self, method, **params):
        self.calls.append((method, params))
        if method == "getUpdates":
            return {"ok": True, "result": self.updates}
        if method == "sendMessage":
            self.next_id += 1
            return {"ok": True, "result": {"message_id": self.next_id}}
        return {"ok": True, "result": True}

    def sent_texts(self):
        return [p.get("text", "") for m, p in self.calls if m in ("sendMessage", "editMessageText")]


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig_file, self.orig_tg = assistant.TRACKER_FILE, assistant.tg
        assistant.TRACKER_FILE = os.path.join(self.tmp, "tracker.enc")
        os.environ.update(TRACKER_KEY="test-secret-key", TELEGRAM_CHAT_ID="7066", TELEGRAM_BOT_TOKEN="t")

    def tearDown(self):
        assistant.TRACKER_FILE, assistant.tg = self.orig_file, self.orig_tg
        for k in ("TRACKER_KEY", "TELEGRAM_CHAT_ID", "TELEGRAM_BOT_TOKEN"):
            os.environ.pop(k, None)

    def job(self):
        return {"key": "SumUp:8003469002", "company": "SumUp", "title": "Senior Android Engineer - KMP",
                "location": "Berlin, Germany", "url": "https://sumup.com/x", "score": 82,
                "matched": ["kotlin"], "warnings": [], "new_for_you": ["kotlin multiplatform"],
                "score_from_text": True, "text": "job text"}

    def test_file_is_encrypted_and_reads_back(self):
        t = {"offset": 5, "jobs": {"abc": dict(self.job(), sent=__import__("time").time(), status="applied")}}
        assistant.save_tracker(t)
        raw = open(assistant.TRACKER_FILE, "rb").read()
        self.assertNotIn(b"SumUp", raw)                       # nobody can read it in the public repo
        self.assertEqual(assistant.load_tracker()["jobs"]["abc"]["company"], "SumUp")

    def test_wrong_key_does_not_crash(self):
        assistant.save_tracker({"offset": 1, "jobs": {}})
        os.environ["TRACKER_KEY"] = "another-key"
        self.assertEqual(assistant.load_tracker(), {"offset": 0, "jobs": {}})

    def test_send_job_then_tap_applied(self):
        fake = FakeTelegram()
        assistant.tg = fake
        tracker = {"offset": 0, "jobs": {}}
        assistant.send_job_with_buttons(self.job(), tracker)
        h = assistant.short_id("SumUp:8003469002")
        self.assertIn(h, tracker["jobs"])
        buttons = fake.calls[-1][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual([b["callback_data"] for row in buttons for b in row], [f"a:{h}", f"n:{h}", f"c:{h}"])

        fake.updates = [{"update_id": 11, "callback_query": {"id": "q1", "data": f"a:{h}",
                         "message": {"message_id": 101, "chat": {"id": 7066}}}}]
        assistant.handle_updates(tracker, cover_letter_fn=lambda job: None)
        self.assertEqual(tracker["jobs"][h]["status"], "applied")
        self.assertEqual(tracker["offset"], 11)
        self.assertTrue(any("✅ Applied on" in t for t in fake.sent_texts()))

        fake.calls.clear()
        fake.updates = [{"update_id": 12, "message": {"chat": {"id": 7066}, "text": "/applied"}}]
        assistant.handle_updates(tracker, cover_letter_fn=lambda job: None)
        self.assertTrue(any("You applied to 1 job" in t and "SumUp" in t for t in fake.sent_texts()))

    def test_strangers_are_ignored(self):
        fake = FakeTelegram([{"update_id": 3, "message": {"chat": {"id": 999}, "text": "/applied"}}])
        assistant.tg = fake
        tracker = {"offset": 0, "jobs": {}}
        assistant.handle_updates(tracker, cover_letter_fn=lambda job: None)
        self.assertEqual(fake.sent_texts(), [])
        self.assertEqual(tracker["offset"], 3)                 # but don't read it again

    def test_cover_letter_button_calls_writer(self):
        fake = FakeTelegram()
        assistant.tg = fake
        tracker = {"offset": 0, "jobs": {}}
        assistant.send_job_with_buttons(self.job(), tracker)
        h = assistant.short_id("SumUp:8003469002")
        asked = []
        fake.updates = [{"update_id": 20, "callback_query": {"id": "q", "data": f"c:{h}",
                         "message": {"message_id": 101, "chat": {"id": 7066}}}}]
        assistant.handle_updates(tracker, cover_letter_fn=lambda job: asked.append(job["company"]))
        self.assertEqual(asked, ["SumUp"])

    def test_stats_and_open_list(self):
        import time
        now = time.time()
        t = {"offset": 0, "jobs": {
            "1": {"company": "A", "title": "Android Dev", "url": "u1", "score": 90, "sent": now, "status": None},
            "2": {"company": "B", "title": "Android Eng", "url": "u2", "score": 50, "sent": now, "status": "applied",
                  "status_at": now},
            "3": {"company": "C", "title": "Android X", "url": "u3", "score": 40, "sent": now, "status": "skipped"}}}
        self.assertIn("✅ Applied: 1", assistant.stats(t))
        self.assertIn("90% A", assistant.open_list(t))
        self.assertNotIn("B:", assistant.open_list(t))


class CoverLetterTests(unittest.TestCase):
    def setUp(self):
        self.orig_tg = assistant.tg
        self.fake = FakeTelegram()
        assistant.tg = self.fake
        os.environ["TELEGRAM_CHAT_ID"] = "7066"

    def tearDown(self):
        assistant.tg = self.orig_tg
        for k in ("TELEGRAM_CHAT_ID", "ANTHROPIC_API_KEY", "MY_CV"):
            os.environ.pop(k, None)

    def test_prompt_contains_your_rules(self):
        job = {"title": "Senior Android Engineer", "company": "NavVis", "url": "u", "text": "Kotlin, Compose"}
        prompt = assistant.cover_letter_prompt(job, CONFIG["cover_letter"], "MY CV TEXT")
        self.assertIn("Do not mention anything time-related", prompt)
        self.assertIn("Nordic BLE to Kable", prompt)
        self.assertIn("AI assistants with markdown instruction and skill files", prompt)
        self.assertIn("MY CV TEXT", prompt)
        self.assertIn("Kotlin, Compose", prompt)

    def test_without_api_key_sends_request_for_claude_app(self):
        assistant.make_cover_letter({"title": "Android Engineer", "company": "NavVis", "url": "https://x"},
                                    CONFIG["cover_letter"])
        text = self.fake.sent_texts()[-1]
        self.assertIn("Copy this into Claude", text)
        self.assertIn("cover letter skill", text)
        self.assertIn("https://x", text)

    def test_with_api_key_sends_letter(self):
        os.environ.update(ANTHROPIC_API_KEY="k", MY_CV="cv")
        orig = assistant.ask_claude
        assistant.ask_claude = lambda prompt, model, key: "Dear NavVis team,\n\nletter body"
        try:
            assistant.make_cover_letter({"title": "Android Engineer", "company": "NavVis", "url": "u"},
                                        CONFIG["cover_letter"])
        finally:
            assistant.ask_claude = orig
        self.assertTrue(any(t.startswith("Dear NavVis team") for t in self.fake.sent_texts()))


if __name__ == "__main__":
    unittest.main()
