#!/usr/bin/env python3
"""scripts/post_threads.py 단위 테스트 —   python3 scripts/test_post_threads.py"""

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

import post_threads  # noqa: E402

DAY = dt.date(2026, 12, 14)
SATURDAY = dt.date(2026, 12, 12)

DATA = {
    "date": "2026-12-14",
    "ipo": {
        "date": "2026-12-14",
        "subscribe": [
            {"name": "데스틴파워", "period": "12/11(금) ~ 12/14(월)", "brokers": "한국투자증권",
             "refund": "12/16(수)", "closeDate": "2026-12-14", "closeDateLabel": "12/14",
             "price": "6,000원", "ipoPrice": "6,000원", "minShares": 20,
             "minEqual": {"shares": 20, "deposit": "60,000원", "basis": "20주 · 증거금률 50%"}},
            {"name": "엠디에스코리아", "brokers": "미래에셋증권", "closeDate": "2026-12-15",
             "closeDateLabel": "12/15", "price": "확정 11,500원", "minShares": 20},
        ],
        "listing": {"hasListing": True, "name": "우리투자스팩1호", "date": "2026-12-14",
                    "ipoPrice": "확정 2,000원", "priceBand": "1,200원 ~ 8,000원 (60~400%)"},
        "upcoming": {
            "subscribe": [
                {"name": "제논", "start": "2026-12-14", "end": "2026-12-15",
                 "price": "확정 8,000원", "brokers": "삼성증권", "refund": "2026-12-17",
                 "minShares": 20},
            ],
            "listing": [
                {"name": "다비오", "date": "2026-12-18", "price": "확정 10,000원"},
            ],
        },
    },
}

INSIGHTS = {"today": {"overview": "엠디에스코리아와 제논의 수요예측 결과를 비교하는 분석이 집중됐습니다."}}


def quiet_day_data():
    return {
        "date": "2026-12-25",
        "ipo": {"date": "2026-12-25", "subscribe": [], "listing": {"hasListing": False},
                "upcoming": {"subscribe": [], "listing": []}},
    }


class TextLengthTest(unittest.TestCase):
    def test_korean_counts_one_emoji_counts_bytes(self):
        self.assertEqual(post_threads.threads_len("가나다"), 3)
        self.assertEqual(post_threads.threads_len("📈"), 4, "이모지는 UTF-8 바이트")

    def test_shorten_stays_within_budget_and_keeps_sentence(self):
        text = "첫 문장입니다. 두 번째 문장이 아주 길게 이어집니다. 세 번째 문장도 있습니다."
        cut = post_threads.shorten(text, 20)
        self.assertLessEqual(post_threads.threads_len(cut), 20)
        self.assertTrue(cut.startswith("첫 문장입니다."))
        self.assertEqual(post_threads.shorten("짧다", 20), "짧다")
        self.assertEqual(post_threads.shorten("아무거나", 0), "")


class BuildPostTest(unittest.TestCase):
    def setUp(self):
        self.post = post_threads.build_post(DATA, INSIGHTS, DAY)

    def test_counts_merge_today_card_and_upcoming(self):
        self.assertEqual(self.post["subscribe"], 3, "오늘 카드 2 + 일정 1")
        self.assertEqual(self.post["listing"], 1, "다른 날 상장(다비오)은 빠진다")

    def test_subscribe_line_has_name_price_deposit_brokers_deadline_refund(self):
        text = self.post["text"]
        self.assertIn("데스틴파워", text)
        self.assertIn("6,000원", text)
        self.assertIn("균등 20주 60,000원", text)
        self.assertIn("한국투자증권", text)
        self.assertIn("마감 12/14", text)
        self.assertIn("환불 12/16(수)", text)

    def test_upcoming_iso_refund_is_shortened(self):
        self.assertIn("환불 12/17", self.post["text"], "2026-12-17 → 12/17")
        self.assertNotIn("2026-12-17", self.post["text"])

    def test_listing_line_has_price_and_first_day_band(self):
        text = self.post["text"]
        self.assertIn("[상장 09:00]", text)
        self.assertIn("우리투자스팩1호", text)
        self.assertIn("확정 2,000원", text)
        self.assertIn("가격제한 1,200원~8,000원", text)

    def test_link_is_last_line_and_insight_included(self):
        lines = self.post["text"].strip().split("\n")
        self.assertEqual(lines[-1], "전체 일정 https://ipo.mydon.kr")
        self.assertTrue(self.post["insight"])
        self.assertIn("💡 ", self.post["text"])

    def test_stays_within_500(self):
        self.assertLessEqual(post_threads.threads_len(self.post["text"]), post_threads.MAX_LEN)
        self.assertEqual(self.post["length"], post_threads.threads_len(self.post["text"]))

    def test_header_has_weekday(self):
        self.assertIn("📈 12/14(월) 공모주", self.post["text"])

    def test_listing_uses_open_price_when_available(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["listing"].update({"openPrice": "13,000원", "openChange": "+8.3%"})
        text = post_threads.build_post(data, INSIGHTS, DAY)["text"]
        self.assertIn("시초 13,000원(+8.3%)", text)
        self.assertNotIn("가격제한", text)

    def test_listing_uses_close_price_after_market(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["listing"].update({"closePrice": "11,850원", "closeChange": "-7.06%"})
        text = post_threads.build_post(data, INSIGHTS, DAY)["text"]
        self.assertIn("종가 11,850원(-7.06%)", text)

    def test_quiet_weekday_says_there_is_nothing(self):
        post = post_threads.build_post(quiet_day_data(), {}, dt.date(2026, 12, 25))
        self.assertEqual(post["subscribe"], 0)
        self.assertEqual(post["listing"], 0)
        self.assertIn("오늘은 청약·상장 일정이 없습니다.", post["text"])

    def test_too_many_items_are_trimmed_but_stay_within_500(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["subscribe"] = [
            {"name": f"테스트종목{i:02d}", "closeDate": "2026-12-14", "closeDateLabel": "12/14",
             "price": "9,900원", "brokers": "한국투자증권 · BNK투자증권",
             "refund": "12/16(수)", "minShares": 20,
             "minEqual": {"shares": 20, "deposit": "99,000원"}}
            for i in range(14)
        ]
        long_insight = {"today": {"overview": "아주 긴 분석 요약입니다. " * 12}}
        post = post_threads.build_post(data, long_insight, DAY)
        self.assertLessEqual(post["length"], post_threads.MAX_LEN)
        self.assertLess(post["shown_subscribe"], 14, "넘치면 종목 수를 줄인다")

    def test_insight_falls_back_to_summary_and_common(self):
        self.assertEqual(post_threads.insight_line({"today": {"summary": ["요약 한 줄"]}}), "요약 한 줄")
        self.assertEqual(post_threads.insight_line({"today": {"common": "공통 의견"}}), "공통 의견")
        self.assertEqual(post_threads.insight_line({}), "")


class CredentialsTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._orig = (post_threads.worker_get_token, post_threads.worker_save_token,
                      post_threads.refresh_long_lived)
        self.worker_row = {"ok": True, "configured": True, "user_id": "12345",
                           "access_token": "old-token", "refreshed_at": "2026-12-01T08:00:00+09:00"}
        post_threads.worker_get_token = lambda url, key, timeout=20: self.calls.append(("get", url)) or self.worker_row
        post_threads.worker_save_token = lambda url, key, uid, tok, stamp, timeout=20: self.calls.append(
            ("save", uid, tok, stamp)) or {"ok": True}
        post_threads.refresh_long_lived = lambda url, tok, timeout=20: self.calls.append(
            ("refresh", tok)) or ("new-token", 5183944)

    def tearDown(self):
        (post_threads.worker_get_token, post_threads.worker_save_token,
         post_threads.refresh_long_lived) = self._orig

    def resolve(self, env=None, now=None):
        return post_threads.resolve_credentials(
            "https://push.example", "key", "https://graph.example/refresh",
            env=env if env is not None else {}, now=now or dt.datetime(2026, 12, 14, 8, 30, tzinfo=post_threads.KST))

    def test_stale_worker_token_is_refreshed_and_saved(self):
        creds = self.resolve()
        self.assertEqual(creds["status"], "ready")
        self.assertEqual(creds["source"], "worker(refreshed)")
        self.assertEqual(creds["token"], "new-token")
        self.assertIn(("refresh", "old-token"), self.calls)
        saved = [c for c in self.calls if c[0] == "save"][0]
        self.assertEqual(saved[1:], ("12345", "new-token", "2026-12-14T08:30:00+09:00"))

    def test_fresh_worker_token_is_used_as_is(self):
        self.worker_row = dict(self.worker_row, refreshed_at="2026-12-13T08:00:00+09:00")
        creds = self.resolve()
        self.assertEqual(creds["token"], "old-token")
        self.assertEqual(creds["source"], "worker")
        self.assertNotIn("refresh", [c[0] for c in self.calls])

    def test_failed_refresh_keeps_old_token(self):
        def boom(url, tok, timeout=20):
            raise post_threads.ThreadsError("HTTP 400 expired")
        post_threads.refresh_long_lived = boom
        creds = self.resolve()
        self.assertEqual(creds["status"], "ready")
        self.assertEqual(creds["token"], "old-token", "갱신이 실패해도 기존 토큰으로 시도")
        self.assertEqual([c for c in self.calls if c[0] == "save"], [])

    def test_env_fallback_when_worker_has_no_token(self):
        self.worker_row = {"ok": True, "configured": False}
        creds = self.resolve(env={"THREADS_ACCESS_TOKEN": "env-token", "THREADS_USER_ID": "999"})
        self.assertEqual(creds["source"], "env")
        self.assertEqual(creds["token"], "env-token")
        self.assertEqual(creds["user_id"], "999")

    def test_no_token_anywhere_is_a_skip(self):
        self.worker_row = {"ok": True, "configured": False}
        creds = self.resolve()
        self.assertEqual(creds["status"], "skip")
        self.assertEqual(creds["token"], "")

    def test_missing_user_id_with_env_token_skips(self):
        self.worker_row = {"ok": True, "configured": False}
        creds = self.resolve(env={"THREADS_ACCESS_TOKEN": "env-token"})
        self.assertEqual(creds["status"], "skip")
        self.assertTrue(any("THREADS_USER_ID" in n for n in creds["notes"]))


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._orig = post_threads._http_json

    def tearDown(self):
        post_threads._http_json = self._orig

    def test_create_uses_text_media_type(self):
        def fake(method, url, params=None, timeout=20, bearer=None):
            self.calls.append((method, url, params))
            return {"id": "container-1"}
        post_threads._http_json = fake
        cid = post_threads.create_container("https://graph.example/v1.0", "123", "본문", "tok")
        self.assertEqual(cid, "container-1")
        method, url, params = self.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://graph.example/v1.0/123/threads")
        self.assertEqual(params, {"media_type": "TEXT", "text": "본문", "access_token": "tok"})

    def test_publish_retries_while_container_is_not_ready(self):
        def fake(method, url, params=None, timeout=20, bearer=None):
            self.calls.append((url, params))
            if len(self.calls) == 1:
                raise post_threads.ThreadsError("HTTP 400 media not ready")
            return {"id": "media-1"}
        post_threads._http_json = fake
        media = post_threads.publish_container("https://graph.example/v1.0", "123", "c1", "tok",
                                               sleep=lambda s: None)
        self.assertEqual(media, "media-1")
        self.assertEqual(self.calls[1][0], "https://graph.example/v1.0/123/threads_publish")
        self.assertEqual(self.calls[1][1], {"creation_id": "c1", "access_token": "tok"})

    def test_worker_save_sends_json_body_with_bearer(self):
        seen = {}

        def fake(method, url, params=None, timeout=20, bearer=None, body_json=None):
            seen.update({"method": method, "url": url, "params": params,
                         "bearer": bearer, "body": body_json})
            return {"ok": True}
        post_threads._http_json = fake
        post_threads.worker_save_token("https://push.example/", "key", "12345", "tok-1234567890",
                                       "2026-12-14T08:30:00+09:00")
        self.assertEqual(seen["url"], "https://push.example/threads/token")
        self.assertEqual(seen["bearer"], "key")
        self.assertIsNone(seen["params"])
        self.assertEqual(seen["body"], {"user_id": "12345", "access_token": "tok-1234567890",
                                        "refreshed_at": "2026-12-14T08:30:00+09:00"})

    def test_publish_does_not_retry_other_errors(self):
        def fake(method, url, params=None, timeout=20, bearer=None):
            self.calls.append(url)
            raise post_threads.ThreadsError("HTTP 401 invalid token")
        post_threads._http_json = fake
        with self.assertRaises(post_threads.ThreadsError):
            post_threads.publish_container("https://graph.example/v1.0", "123", "c1", "tok",
                                           sleep=lambda s: None)
        self.assertEqual(len(self.calls), 1)


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(DATA, self.tmp, ensure_ascii=False)
        self.tmp.close()
        self.ins = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(INSIGHTS, self.ins, ensure_ascii=False)
        self.ins.close()
        self.published = []
        self._orig = (post_threads.create_container, post_threads.publish_container,
                      post_threads._http_json, post_threads.resolve_credentials)
        post_threads._http_json = lambda *a, **k: self.fail("네트워크를 쓰면 안 됩니다")
        post_threads.create_container = lambda base, uid, text, tok, timeout=20: (
            self.published.append(("container", uid, text)) or "c1")
        post_threads.publish_container = lambda base, uid, cid, tok, **k: (
            self.published.append(("publish", cid)) or "m1")
        post_threads.resolve_credentials = lambda *a, **k: {"status": "ready", "user_id": "123",
                                                           "token": "tok", "source": "worker", "notes": []}

    def tearDown(self):
        (post_threads.create_container, post_threads.publish_container,
         post_threads._http_json, post_threads.resolve_credentials) = self._orig
        os.unlink(self.tmp.name)
        os.unlink(self.ins.name)

    def write_data(self, data):
        with open(self.tmp.name, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    def run_main(self, *args, data=None):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = post_threads.main(["--data", self.tmp.name, "--insights", self.ins.name, *args])
        return code, buf.getvalue()

    def test_dry_run_prints_text_and_never_calls_api(self):
        code, out = self.run_main("--dry-run", "--date", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertEqual(self.published, [])
        self.assertIn("데스틴파워", out)
        self.assertIn("/500", out)
        self.assertIn("dry-run", out)

    def test_weekday_with_items_publishes_container_then_media(self):
        code, out = self.run_main("--date", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertEqual([p[0] for p in self.published], ["container", "publish"])
        self.assertIn("발행 완료: m1", out)
        text = self.published[0][2]
        self.assertTrue(text.endswith("https://ipo.mydon.kr"))

    def test_saturday_skips_without_api(self):
        code, out = self.run_main("--date", "2026-12-12")
        self.assertEqual(code, 0)
        self.assertEqual(self.published, [])
        self.assertIn("주말", out)

    def test_weekend_can_be_forced(self):
        code, _ = self.run_main("--date", "2026-12-12", "--force")
        self.assertEqual(code, 0)
        self.assertEqual([p[0] for p in self.published], ["container", "publish"])

    def test_quiet_weekday_skips(self):
        self.write_data(quiet_day_data())
        code, out = self.run_main("--date", "2026-12-25")
        self.assertEqual(code, 0)
        self.assertEqual(self.published, [])
        self.assertIn("0건", out)

    def test_quiet_weekday_can_be_forced(self):
        self.write_data(quiet_day_data())
        code, out = self.run_main("--date", "2026-12-25", "--force")
        self.assertEqual(code, 0)
        self.assertEqual([p[0] for p in self.published], ["container", "publish"])
        self.assertIn("일정이 없습니다", self.published[0][2])

    def test_missing_token_skips_with_exit_zero(self):
        post_threads.resolve_credentials = lambda *a, **k: {
            "status": "skip", "user_id": "", "token": "", "source": "", "notes": []}
        code, out = self.run_main("--date", "2026-12-14")
        self.assertEqual(code, 0)
        self.assertEqual(self.published, [])
        self.assertIn("건너뜀", out)
        self.assertIn("THREADS_ACCESS_TOKEN", out)

    def test_cli_token_overrides_credentials(self):
        post_threads.resolve_credentials = lambda *a, **k: self.fail("CLI 토큰이 있으면 조회하지 않습니다")
        code, _ = self.run_main("--date", "2026-12-14", "--token", "t", "--user-id", "42")
        self.assertEqual(code, 0)
        self.assertEqual(self.published[0][1], "42")

    def test_api_failure_returns_one(self):
        def boom(base, uid, text, tok, timeout=20):
            raise post_threads.ThreadsError("HTTP 400 bad")
        post_threads.create_container = boom
        code, out = self.run_main("--date", "2026-12-14")
        self.assertEqual(code, 1)
        self.assertIn("실패", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
