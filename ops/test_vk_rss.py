from copy import deepcopy
from datetime import timedelta
import unittest
from xml.etree import ElementTree as ET
from vk_rss import FOOTER, NOTICE, Invalid, stage, moscow, ROUTES

EMPTY = """<rss version="2.0"><channel><title>8ET — Бесплатные прогнозы на спорт</title>
<link>https://8et.ru/</link></channel></rss>""".encode()


class FeedTest(unittest.TestCase):
    def setUp(self):
        self.now = moscow("2026-12-30T12:44:00Z")
        detail = "Разбор матча. " * 14
        self.row = dict(route="vk", id="mock-001", key="nhl", league="НХЛ",
                        match="Тест А — Тест Б", sport="hockey", status="UPCOMING",
                        event_at="2026-12-30T19:00:00Z", verified_at="2026-12-30T12:10:00Z",
                        sources=["https://www.nhl.com/schedule"],
                        text="\n\n".join(["Бесплатные прогнозы на НХЛ: Тест А — Тест Б",
                                          "Начало: 30.12 в 22:00 МСК.", detail * 2,
                                          "А & Б. " + detail, "Темп игры. " + detail, NOTICE, FOOTER]))
        self.slot = dict(slot=15, rows=[self.row], missing_routes=sorted(ROUTES - {"vk"}))
        self.doc = dict(version=1, day="2026-12-30", items=[self.slot])

    def test_one_and_only_one(self):
        feed, status = stage(self.doc, EMPTY, self.now)
        self.assertEqual(status, "rss_ready_wall_unverified")
        items = ET.fromstring(feed).findall("channel/item")
        self.assertEqual(len(items), 1)
        self.assertIn("А & Б", items[0].findtext("description"))
        self.assertEqual(stage(self.doc, feed, self.now), (feed, "already_in_feed"))
        self.row["id"] = "mock-002"
        self.row["text"] = self.row["text"].replace("Тест А", "Тест В")
        self.assertEqual(stage(self.doc, feed, self.now), (feed, "slot_used"))

    def test_stale_and_early(self):
        for delta in [-1, 60, 1440]:
            self.assertEqual(stage(self.doc, EMPTY, self.now+timedelta(minutes=delta))[0], EMPTY)

    def test_delay_crossing_hour_cannot_duplicate(self):
        feed, _ = stage(self.doc, EMPTY, self.now)
        later = self.now + timedelta(minutes=30)
        self.assertEqual(stage(self.doc, feed, later), (feed, "already_in_feed"))
        self.row["id"] = "mock-002"
        self.row["text"] = self.row["text"].replace("Тест А", "Тест В")
        self.assertEqual(stage(self.doc, feed, later), (feed, "slot_used"))
        self.assertEqual(stage(self.doc, EMPTY, later)[1], "rss_ready_wall_unverified")
        self.assertEqual(stage(self.doc, EMPTY, self.now + timedelta(minutes=59))[1],
                         "rss_ready_wall_unverified")

    def test_stale_source_still_blocked_on_delayed_run(self):
        self.row["verified_at"] = "2026-12-30T10:15:00Z"
        self.assertEqual(stage(self.doc, EMPTY, self.now)[1], "rss_ready_wall_unverified")
        with self.assertRaisesRegex(Invalid, "stale_verification"):
            stage(self.doc, EMPTY, self.now + timedelta(minutes=30))

    def test_midnight_and_new_year(self):
        self.doc["day"] = "2026-12-31"
        self.slot["slot"] = 20
        now = moscow("2026-12-31T17:44:00Z")
        self.row.update(event_at="2026-12-31T21:00:00Z", verified_at="2026-12-31T17:40:00Z")
        with self.assertRaisesRegex(Invalid, "invalid_copy"):
            stage(self.doc, EMPTY, now)
        self.row["text"] = self.row["text"].replace("30.12 в 22:00", "01.01 в 00:00")
        feed, status = stage(self.doc, EMPTY, now)
        self.assertEqual(status, "rss_ready_wall_unverified")
        self.assertIn("01.01 в 00:00", ET.fromstring(feed).findtext("channel/item/description"))
        self.assertEqual(stage(self.doc, EMPTY, now + timedelta(days=1))[1], "queue_not_today")
        self.row["event_at"] = "2027-01-01T06:00:00Z"
        with self.assertRaisesRegex(Invalid, "not_upcoming"):
            stage(self.doc, EMPTY, now)

    def test_next_day_game_and_minimum_lead(self):
        self.row["event_at"] = "2026-12-31T02:30:00Z"
        self.row["text"] = self.row["text"].replace("30.12 в 22:00", "31.12 в 05:30")
        self.assertEqual(stage(self.doc, EMPTY, self.now)[1], "rss_ready_wall_unverified")
        self.row["event_at"] = "2026-12-30T13:30:00Z"
        self.row["text"] = self.row["text"].replace("31.12 в 05:30", "30.12 в 16:30")
        self.assertEqual(stage(self.doc, EMPTY, self.now)[1], "rss_ready_wall_unverified")
        with self.assertRaisesRegex(Invalid, "not_upcoming"):
            stage(self.doc, EMPTY, self.now + timedelta(minutes=30))

    def test_reject_bad_inputs(self):
        for field, value in [("sources", ["https://nhl.com.example.org/test"]),
                             ("verified_at", "2026-12-30T09:00:00Z"),
                             ("verified_at", "2026-12-30T12:45:00Z"),
                             ("event_at", "2026-12-30T13:00:00Z"),
                             ("status", "FINAL"), ("text", "DRAFT"), ("route", "max")]:
            with self.subTest(field=field), self.assertRaises(Invalid):
                doc = deepcopy(self.doc)
                doc["items"][0]["rows"][0][field] = value
                stage(doc, EMPTY, self.now)

    def test_other_channels(self):
        self.row["route"] = "max"
        self.slot["missing_routes"] = sorted(ROUTES - {"max"})
        self.assertEqual(stage(self.doc, EMPTY, self.now), (EMPTY, "no_vk_row"))

    def test_no_repeated_match(self):
        self.slot["missing_routes"].remove("max")
        self.slot["rows"].append(dict(self.row, route="max"))
        with self.assertRaises(Invalid):
            stage(self.doc, EMPTY, self.now)

    def test_do_not_rewrite_unrelated_xml(self):
        with self.assertRaises(Invalid):
            stage(self.doc, EMPTY.replace(b'8et.ru', b'other.ru'), self.now)
