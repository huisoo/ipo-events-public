#!/usr/bin/env python3
"""scripts/send_push.py 단위 테스트 —   python3 scripts/test_send_push.py"""

import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import send_push  # noqa: E402

DAY = dt.date(2026, 12, 14)

DATA = {
    "date": "2026-12-14",
    "ipo": {
        "date": "2026-12-14",
        "subscribe": [
            {"name": "데스틴파워", "closeDate": "2026-12-14", "price": "6,000원", "brokers": "한국투자증권"},
            {"name": "엠디에스코리아", "closeDate": "2026-12-15", "price": "확정 9,500원"},
        ],
        "listing": {"hasListing": True, "name": "우리투자스팩1호", "date": "2026-12-14",
                    "ipoPrice": "확정 2,000원", "brokers": "우리투자증권"},
        "upcoming": {
            "subscribe": [
                {"name": "데스틴파워", "start": "2026-12-11", "end": "2026-12-14", "price": "확정 6,000원"},
                {"name": "제논", "start": "2026-12-14", "end": "2026-12-15", "price": "확정 8,000원"},
            ],
            "listing": [
                {"name": "우리투자스팩1호", "date": "2026-12-14", "price": "확정 2,000원"},
                {"name": "다비오", "date": "2026-12-18", "price": "확정 10,000원"},
                {"name": "범한메카텍(구.두산메카텍)", "date": "2026-12-14", "price": "확정 22,800원"},
            ],
        },
    },
}

SLUGS = {"데스틴파워": "deseutinpawo", "다비오": "dabio"}


class BuildPayloadTest(unittest.TestCase):
    def test_listing_includes_today_card_and_upcoming_once(self):
        items = send_push.listing_items(DATA, DAY, SLUGS)
        names = [it["name"] for it in items]
        self.assertEqual(names.count("우리투자스팩1호"), 1, "오늘 카드와 일정에 같은 종목이 있어도 한 번만")
        self.assertIn("범한메카텍(구.두산메카텍)", names)
        self.assertNotIn("다비오", names, "다른 날 상장은 빠진다")
        self.assertEqual(items[0]["slug"], "uritujaseupaek1ho")

    def test_listing_slug_falls_back_to_generator_rule(self):
        items = send_push.listing_items(DATA, DAY, SLUGS)
        by_name = {it["name"]: it for it in items}
        self.assertEqual(by_name["범한메카텍(구.두산메카텍)"]["slug"], "beomhanmekatek-gu-dusanmekatek")

    def test_listing_price_and_brokers_are_carried(self):
        items = send_push.listing_items(DATA, DAY, SLUGS)
        first = items[0]
        self.assertEqual(first["price"], "확정 2,000원")
        self.assertEqual(first["brokers"], "우리투자증권")

    def test_closing_uses_close_date_and_upcoming_end(self):
        items = send_push.closing_items(DATA, DAY, SLUGS)
        names = [it["name"] for it in items]
        self.assertEqual(names.count("데스틴파워"), 1, "오늘 카드와 일정에 같은 종목이 있어도 한 번만")
        self.assertNotIn("제논", names, "12/15 마감은 12/15 에만")
        self.assertNotIn("엠디에스코리아", names)
        tomorrow = send_push.closing_items(DATA, dt.date(2026, 12, 15), SLUGS)
        self.assertEqual([it["name"] for it in tomorrow], ["엠디에스코리아", "제논"][:len(tomorrow)])
        self.assertIn("제논", [it["name"] for it in tomorrow])
        self.assertIn("엠디에스코리아", [it["name"] for it in tomorrow])

    def test_nothing_on_a_quiet_day(self):
        self.assertEqual(send_push.listing_items(DATA, dt.date(2026, 12, 25), SLUGS), [])
        self.assertEqual(send_push.closing_items(DATA, dt.date(2026, 12, 25), SLUGS), [])

    def test_payload_shape(self):
        p = send_push.build_payload(DATA, "listing", DAY, SLUGS)
        self.assertEqual(set(p), {"kind", "date", "items"})
        self.assertEqual(p["date"], "2026-12-14")
        self.assertEqual(p["kind"], "listing")
        for it in p["items"]:
            self.assertEqual(set(it), {"name", "slug", "price", "brokers"})

    def test_price_is_trimmed(self):
        data = {"ipo": {"listing": {"hasListing": True, "name": "X", "date": "2026-12-14",
                                    "ipoPrice": "  확정   2,000원  "}}}
        items = send_push.listing_items(data, DAY, {})
        self.assertEqual(items[0]["price"], "확정 2,000원")


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(DATA, self.tmp, ensure_ascii=False)
        self.tmp.close()
        self.calls = []
        self._orig = send_push.post_send
        send_push.post_send = lambda url, key, payload, timeout=20: self.calls.append(payload) or {"ok": True, "sent": 1}

    def tearDown(self):
        send_push.post_send = self._orig
        os.unlink(self.tmp.name)

    def run_main(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = send_push.main(["--data", self.tmp.name, *args])
        return code, buf.getvalue()

    def test_sends_when_items_exist(self):
        code, out = self.run_main("--kind", "listing", "--date", "2026-12-14",
                                  "--worker", "https://push.example", "--api-key", "k")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["kind"], "listing")
        self.assertTrue(self.calls[0]["items"])
        self.assertNotIn("dryRun", self.calls[0])
        self.assertIn("우리투자스팩1호", out)

    def test_dry_run_sets_flag(self):
        code, _ = self.run_main("--kind", "closing", "--date", "2026-12-14", "--dry-run",
                                "--worker", "https://push.example", "--api-key", "k")
        self.assertEqual(code, 0)
        self.assertTrue(self.calls[0].get("dryRun"))

    def test_no_items_skips_request(self):
        code, out = self.run_main("--kind", "closing", "--date", "2026-12-25",
                                  "--worker", "https://push.example", "--api-key", "k")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [])
        self.assertIn("발송하지 않습니다", out)

    def test_missing_worker_is_an_error_when_there_is_something_to_send(self):
        with self.assertRaises(SystemExit):
            self.run_main("--kind", "listing", "--date", "2026-12-14", "--api-key", "k")

    def test_missing_api_key_is_an_error(self):
        with self.assertRaises(SystemExit):
            self.run_main("--kind", "listing", "--date", "2026-12-14", "--worker", "https://push.example")

    def test_print_only_never_calls_worker(self):
        code, out = self.run_main("--kind", "listing", "--date", "2026-12-14", "--print-only")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [])
        self.assertIn('"kind": "listing"', out)

    def test_test_kind_sends_even_without_items(self):
        code, _ = self.run_main("--kind", "test", "--worker", "https://push.example", "--api-key", "k")
        self.assertEqual(code, 0)
        self.assertEqual(self.calls[0]["kind"], "test")


if __name__ == "__main__":
    unittest.main(verbosity=2)
