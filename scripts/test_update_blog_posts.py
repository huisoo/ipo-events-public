"""Run with python -m unittest discover -s scripts -p test_update_blog_posts.py."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import update_blog_posts
import update_insights

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title><![CDATA[재테크의 여왕 슈엔슈]]></title>
  <item>
    <title><![CDATA[12월 첫째주 금융 재테크 일정]]></title>
    <link><![CDATA[https://blog.naver.com/xuenxu/224496974071?fromRss=true&trackingCode=rss]]></link>
    <guid>https://blog.naver.com/xuenxu/224496974071</guid>
    <category><![CDATA[재테크 일정]]></category>
    <pubDate>Sun, 29 Nov 2026 15:31:47 +0900</pubDate>
    <description><![CDATA[다음주에는 <b>2종목</b>의 공모주 상장이 있습니다.<br>엔키화이트햇 청약도 예정되어 있습니다.]]></description>
  </item>
</channel></rss>
"""

LONG_BODY = (
    "벌써 11월이 다 지나가네요. 다음주 금융 재테크 일정 확인해봅니다. "
    "다음주에는 2종목의 공모주 상장이 있습니다. 엔키화이트햇의 공모주 청약이 있는데 수요예측 결과도 잘 나올 것으로 봅니다. "
    "큐리언트는 실권주 없이 진행되고 캐스텍코리아 일반공모청약은 추천하지 않습니다. "
    + "덧붙이는 문장입니다. " * 40
)


def post(post_id="1", title="", category="", body="", published="2026-11-29T15:31:47+09:00"):
    return {"id": post_id, "title": title, "url": f"https://blog.naver.com/xuenxu/{post_id}",
            "category": category, "published": published, "text": body}


class BlogFeedTest(unittest.TestCase):
    def test_feed_items_are_parsed_with_clean_url_and_kst_time(self):
        feed = update_blog_posts.blog_feed(FEED)
        self.assertEqual(feed["name"], "재테크의 여왕 슈엔슈")
        self.assertEqual(len(feed["posts"]), 1)
        item = feed["posts"][0]
        self.assertEqual(item["id"], "224496974071")
        self.assertEqual(item["url"], "https://blog.naver.com/xuenxu/224496974071")
        self.assertEqual(item["published"], "2026-11-29T15:31:47+09:00")
        self.assertEqual(item["category"], "재테크 일정")
        self.assertEqual(item["text"], "다음주에는 2종목 의 공모주 상장이 있습니다. 엔키화이트햇 청약도 예정되어 있습니다.")

    def test_items_without_post_number_or_date_are_skipped(self):
        broken = FEED.replace("<guid>https://blog.naver.com/xuenxu/224496974071</guid>", "").replace(
            "/224496974071?fromRss", "/?fromRss")
        self.assertEqual(update_blog_posts.blog_feed(broken)["posts"], [])


class IpoFilterTest(unittest.TestCase):
    def test_title_keyword_is_included(self):
        self.assertTrue(update_blog_posts.is_ipo_post(post(title="케이엠에프 공모주 청약 철회")))

    def test_els_and_bond_posts_are_excluded(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            post(title="11.12 추천 ELS 가입의사 확정", category="재테크 상품 정보", body="ELS 청약하셨던 분들은 확정하세요.")))
        self.assertFalse(update_blog_posts.is_ipo_post(
            post(title="11월 개인투자용 국채의 모든 것", category="재테크 상품 정보", body="공모주와 다른 국채 안내")))

    def test_ipo_category_post_is_included_without_title_keyword(self):
        self.assertTrue(update_blog_posts.is_ipo_post(
            post(title="11.17 에이엘로봇 증권발행실적보고서", category="공모주(IPO)/실권주 정보",
                 body="내일은 에이엘로봇 상장일입니다.")))

    def test_market_diary_mention_in_body_is_excluded(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            post(title="11.23 코스피 매도 사이드카 발동", category="따끈한 경제소식",
                 body="내일 공모주 엠비디 상장일입니다. 저는 청약 패스했습니다.")))

    def test_schedule_post_mentioning_ipo_in_body_is_included(self):
        self.assertTrue(update_blog_posts.is_ipo_post(
            post(title="12월 첫째주 금융 재테크 일정", category="재테크 일정",
                 body="다음주에는 2종목의 공모주 상장이 있습니다.")))

    def test_unrelated_diary_post_is_excluded(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            post(title="[2026년 7월] 부산 기장 가족여행", category="국내여행", body="아난티에서 호캉스")))


class SummaryTest(unittest.TestCase):
    def test_fallback_summary_picks_informative_sentences(self):
        result = update_blog_posts.description_summary(post(body=LONG_BODY))
        self.assertEqual(result["summarySource"], "description")
        self.assertEqual(len(result["summary"]), 3)
        self.assertTrue(all("벌써" not in line for line in result["summary"]))
        self.assertTrue(all(len(line) <= update_blog_posts.MAX_SUMMARY_CHARS + 1 for line in result["summary"]))

    def test_fallback_summary_is_none_without_usable_text(self):
        self.assertIsNone(update_blog_posts.description_summary(post(body="안녕하세요. 벌써 12월입니다.")))

    def test_gemini_summary_is_used_when_available(self):
        calls = []

        def fake_gemini(key, item):
            calls.append(item["id"])
            return {"summary": ["첫 문장", "둘째 문장", "셋째 문장"], "summarySource": "post"}

        with (patch.object(update_blog_posts, "gemini_summary", fake_gemini)):
            writer = update_blog_posts.summary_writer("test")
            result = writer(post(post_id="2", body=LONG_BODY))
        self.assertEqual(result["summarySource"], "post")
        self.assertEqual(calls, ["2"])

    def test_writer_falls_back_to_body_sentences_without_key(self):
        writer = update_blog_posts.summary_writer(None)
        self.assertEqual(writer(post(body=LONG_BODY))["summarySource"], "description")


class UpdatePostsTest(unittest.TestCase):
    now = dt.datetime(2026, 11, 30, 9, tzinfo=update_blog_posts.KST)

    def feed(self, *posts):
        return {"name": "재테크의 여왕 슈엔슈", "posts": list(posts)}

    def test_new_post_is_saved_with_summary_and_blog_block(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"videos": {"v" * 11: {"title": "영상"}}}), encoding="utf-8")
            added = update_blog_posts.update_posts(
                self.feed(post(post_id="1", title="공모주 청약 철회", body=LONG_BODY)),
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 1)
        self.assertEqual(saved["posts"]["1"]["title"], "공모주 청약 철회")
        self.assertEqual(saved["posts"]["1"]["collectedAt"], self.now.isoformat(timespec="seconds"))
        self.assertEqual(len(saved["posts"]["1"]["summary"]), 3)
        self.assertEqual(saved["blog"]["url"], "https://blog.naver.com/xuenxu")
        self.assertEqual(saved["blog"]["rss"], "https://rss.blog.naver.com/xuenxu.xml")
        self.assertIn("v" * 11, saved["videos"])

    def test_existing_summary_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"posts": {"1": {
                "title": "공모주 청약 철회", "url": "https://blog.naver.com/xuenxu/1",
                "published": "2026-11-29T15:31:47+09:00", "collectedAt": "2026-11-29T16:00:00+09:00",
                "summary": ["손으로 정리한 문장"], "summarySource": "post"}}}, ensure_ascii=False), encoding="utf-8")
            update_blog_posts.update_posts(
                self.feed(post(post_id="1", title="공모주 청약 철회", body=LONG_BODY)),
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["posts"]["1"]["summary"], ["손으로 정리한 문장"])
        self.assertEqual(saved["posts"]["1"]["summarySource"], "post")
        self.assertEqual(saved["posts"]["1"]["collectedAt"], "2026-11-29T16:00:00+09:00")

    def test_non_ipo_posts_are_not_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            added = update_blog_posts.update_posts(
                self.feed(post(post_id="5", title="11.12 추천 ELS 가입의사 확정", category="재테크 상품 정보",
                               body="지난주 추천 ELS 청약하셨던 분들은 가입의사 확정하세요.")),
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 0)
        self.assertEqual(saved["posts"], {})

    def test_posts_outside_the_week_are_not_added_and_old_ones_are_pruned(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"posts": {"9": {
                "title": "오래된 글", "url": "https://blog.naver.com/xuenxu/9",
                "published": "2026-11-01T09:00:00+09:00", "collectedAt": "2026-11-01T09:00:00+09:00"}}},
                ensure_ascii=False), encoding="utf-8")
            added = update_blog_posts.update_posts(
                self.feed(post(post_id="8", title="지난달 공모주 청약", published="2026-11-10T09:00:00+09:00"),
                          post(post_id="1", title="공모주 청약 철회", body=LONG_BODY)),
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 1)
        self.assertEqual(set(saved["posts"]), {"1"})

    def test_unchanged_run_does_not_rewrite_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            update_blog_posts.update_posts(
                self.feed(post(post_id="1", title="공모주 청약 철회", body=LONG_BODY)),
                self.now, path, update_blog_posts.summary_writer(None))
            before = path.stat().st_mtime_ns
            update_blog_posts.update_posts(
                self.feed(post(post_id="1", title="공모주 청약 철회", body=LONG_BODY)),
                self.now + dt.timedelta(hours=2), path, update_blog_posts.summary_writer(None))
            after = path.stat().st_mtime_ns
        self.assertEqual(before, after)


class InsightFileTest(unittest.TestCase):
    def test_video_update_keeps_blog_posts(self):
        now = dt.datetime(2026, 11, 30, 9, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"videos": {}, "posts": {"1": {"title": "공모주 글"}},
                                        "blog": {"url": "https://blog.naver.com/xuenxu"}},
                                       ensure_ascii=False), encoding="utf-8")
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                update_insights.update_insights([], now, path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["posts"], {"1": {"title": "공모주 글"}})
        self.assertEqual(saved["blog"]["url"], "https://blog.naver.com/xuenxu")


if __name__ == "__main__":
    unittest.main()
