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


def blog_post(post_id, title="", category="", body="", blog=None,
              published="2026-11-29T15:31:47+09:00"):
    config = blog or update_blog_posts.BLOGS[0]
    return {"id": post_id, "title": title, "url": f"{config['url']}/{post_id}",
            "category": category, "published": published, "text": body,
            "source": config["name"], "blogId": config["id"]}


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

    def test_blog_id_digits_do_not_become_the_post_number(self):
        raw = FEED.replace("xuenxu", "next200208")
        feed = update_blog_posts.blog_feed(raw, "next200208")
        self.assertEqual(feed["posts"][0]["id"], "224496974071")
        self.assertEqual(feed["posts"][0]["url"], "https://blog.naver.com/next200208/224496974071")

    def test_postview_link_uses_logno(self):
        raw = FEED.replace("https://blog.naver.com/xuenxu/224496974071?fromRss=true&trackingCode=rss",
                           "https://blog.naver.com/PostView.naver?blogId=msql&logNo=224496974071&redirect=Dlog")
        raw = raw.replace("<guid>https://blog.naver.com/xuenxu/224496974071</guid>", "")
        self.assertEqual(update_blog_posts.blog_feed(raw, "msql")["posts"][0]["id"], "224496974071")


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


class BlogConfigTest(unittest.TestCase):
    def test_four_blogs_are_configured(self):
        self.assertEqual([blog["id"] for blog in update_blog_posts.BLOGS],
                         ["xuenxu", "soonupp", "next200208", "msql"])
        for blog in update_blog_posts.BLOGS:
            self.assertEqual(blog["rss"], f"https://rss.blog.naver.com/{blog['id']}.xml")
            self.assertEqual(blog["url"], f"https://blog.naver.com/{blog['id']}")

    def test_feed_items_carry_their_blog(self):
        raw = FEED.replace("xuenxu", "msql")
        feed = update_blog_posts.blog_feed(raw, "msql")
        self.assertEqual(feed["id"], "msql")
        self.assertEqual(feed["name"], "소유보다 경험 (아이언)")
        self.assertEqual(feed["rss"], "https://rss.blog.naver.com/msql.xml")
        self.assertEqual(feed["posts"][0]["source"], "소유보다 경험 (아이언)")
        self.assertEqual(feed["posts"][0]["blogId"], "msql")

    def test_unknown_blog_id_is_rejected(self):
        with self.assertRaises(ValueError):
            update_blog_posts.blog_feed(FEED, "nope")


class PerBlogFilterTest(unittest.TestCase):
    soonupp = "soonupp"
    saenseang = "next200208"
    iron = "msql"

    def test_soonupp_fortune_category_is_excluded_even_with_keyword(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            blog_post("1", title="스팩공모주 에스케이증권제14호스팩 내일 주식운세는?",
                      category="호로스 주식운세와 함께", body="스팩공모주는 SK증권이 주관하였습니다.",
                      blog=update_blog_posts.blog_config(self.soonupp)), self.soonupp))

    def test_soonupp_ipo_category_and_sell_review_are_included(self):
        self.assertTrue(update_blog_posts.is_ipo_post(
            blog_post("2", title="엔키화이트햇 공모주청약", category="IPO공모주",
                      blog=update_blog_posts.blog_config(self.soonupp)), self.soonupp))
        self.assertTrue(update_blog_posts.is_ipo_post(
            blog_post("3", title="신규상장주식 하나에어로 매도 후기", category="보유주식 매도후기",
                      blog=update_blog_posts.blog_config(self.soonupp)), self.soonupp))

    def test_soonupp_book_review_is_excluded(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            blog_post("4", title="《사이버 레질리언스》 서평", category="책(서평)과 함께",
                      body="공모주와는 상관없는 보안 책 이야기",
                      blog=update_blog_posts.blog_config(self.soonupp)), self.soonupp))

    def test_saenseang_econ_diary_is_excluded(self):
        self.assertFalse(update_blog_posts.is_ipo_post(
            blog_post("5", title="예금, 적금 이자 높은 은행 12월 금리 비교", category="[피드메이커 4기] 경제",
                      body="공모주 청약 일정도 함께 살펴봅니다.",
                      blog=update_blog_posts.blog_config(self.saenseang)), self.saenseang))

    def test_saenseang_ipo_category_is_included_without_keyword(self):
        self.assertTrue(update_blog_posts.is_ipo_post(
            blog_post("6", title="이노보테라퓨틱스 상장철회 결정되었습니다", category="공모주",
                      body="DART 공시를 통해 상장을 철회했습니다.",
                      blog=update_blog_posts.blog_config(self.saenseang)), self.saenseang))

    def test_iron_listing_volume_post_is_included_by_category(self):
        self.assertTrue(update_blog_posts.is_ipo_post(
            blog_post("7", title="[12/3 상장] 신영스팩12호 상장일 최종 유통물량", category="배정/유통물량",
                      body="내일은 신영스팩12호의 상장일입니다.",
                      blog=update_blog_posts.blog_config(self.iron)), self.iron))

    def test_unknown_category_without_keyword_is_excluded_for_every_blog(self):
        for blog in update_blog_posts.BLOGS:
            self.assertFalse(update_blog_posts.is_ipo_post(
                blog_post("8", title="주말 가족 나들이", category="일상이야기", body="아이들과 공원에 다녀왔습니다.",
                          blog=blog), blog))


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


class MultiBlogUpdateTest(unittest.TestCase):
    now = dt.datetime(2026, 11, 30, 9, tzinfo=update_blog_posts.KST)

    def feed(self, blog_id, *posts):
        config = update_blog_posts.blog_config(blog_id)
        return {"id": config["id"], "name": config["name"], "url": config["url"],
                "rss": config["rss"], "posts": list(posts)}

    def test_each_post_keeps_its_blog_source_and_blogs_list_is_saved(self):
        xuenxu, iron = update_blog_posts.blog_config("xuenxu"), update_blog_posts.blog_config("msql")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            added = update_blog_posts.update_posts(
                [self.feed("xuenxu", blog_post("1", title="공모주 청약 철회", body=LONG_BODY, blog=xuenxu)),
                 self.feed("msql", blog_post("2", title="데스틴파워 공모주 청약 정보",
                                             category="기업분석", body=LONG_BODY, blog=iron))],
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 2)
        self.assertEqual(saved["posts"]["1"]["source"], "재테크의 여왕 슈엔슈")
        self.assertEqual(saved["posts"]["1"]["blogId"], "xuenxu")
        self.assertEqual(saved["posts"]["2"]["source"], "소유보다 경험 (아이언)")
        self.assertEqual(saved["posts"]["2"]["blogId"], "msql")
        self.assertEqual([blog["id"] for blog in saved["blogs"]],
                         ["xuenxu", "soonupp", "next200208", "msql"])
        self.assertEqual(saved["blogs"][3]["name"], "소유보다 경험 (아이언)")
        self.assertEqual(saved["blog"]["name"], "재테크의 여왕 슈엔슈")
        self.assertEqual(saved["blog"]["rss"], "https://rss.blog.naver.com/xuenxu.xml")

    def test_blog_that_failed_to_load_keeps_its_previous_meta(self):
        iron = update_blog_posts.blog_config("msql")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            update_blog_posts.update_posts(
                [self.feed("msql", blog_post("2", title="데스틴파워 공모주 청약 정보", category="기업분석",
                                             body=LONG_BODY, blog=iron))],
                self.now, path, update_blog_posts.summary_writer(None))
            update_blog_posts.update_posts(
                [self.feed("xuenxu", blog_post("3", title="공모주 청약 철회", body=LONG_BODY))],
                self.now + dt.timedelta(hours=2), path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([blog["id"] for blog in saved["blogs"]],
                         ["xuenxu", "soonupp", "next200208", "msql"])
        self.assertIn("2", saved["posts"])

    def test_posts_saved_before_multiple_blogs_get_their_source_from_the_url(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"posts": {"9": {
                "title": "삼성바이오로직스 실권주 일반공모", "url": "https://blog.naver.com/soonupp/9",
                "published": "2026-11-26T09:00:00+09:00", "collectedAt": "2026-11-26T09:00:00+09:00"}}},
                ensure_ascii=False), encoding="utf-8")
            update_blog_posts.update_posts([self.feed("xuenxu")], self.now, path,
                                           update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["posts"]["9"]["source"], "전광석화의 공모주 투자")
        self.assertEqual(saved["posts"]["9"]["blogId"], "soonupp")

    def test_description_summary_is_upgraded_to_ai_summary_when_budget_allows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"posts": {"1": {
                "title": "공모주 청약 철회", "url": "https://blog.naver.com/xuenxu/1",
                "published": "2026-11-29T15:31:47+09:00", "collectedAt": "2026-11-29T16:00:00+09:00",
                "summary": ["본문 발췌 문장"], "summarySource": "description"}}}, ensure_ascii=False),
                encoding="utf-8")
            with patch.object(update_blog_posts, "gemini_summary",
                              return_value={"summary": ["첫 문장", "둘째 문장", "셋째 문장"],
                                            "summarySource": "post"}):
                update_blog_posts.update_posts(
                    [self.feed("xuenxu", post("1", title="공모주 청약 철회", body=LONG_BODY))],
                    self.now, path, update_blog_posts.summary_writer("test"))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["posts"]["1"]["summarySource"], "post")
        self.assertEqual(saved["posts"]["1"]["summary"], ["첫 문장", "둘째 문장", "셋째 문장"])


class MaxPostsTest(unittest.TestCase):
    """아이언(msql)처럼 하루에도 여러 건 올라오는 블로그는 최신 N건만 남깁니다."""

    now = dt.datetime(2026, 11, 30, 9, tzinfo=update_blog_posts.KST)
    iron = update_blog_posts.blog_config("msql")

    def feed(self, blog_id, *posts):
        config = update_blog_posts.blog_config(blog_id)
        return {"id": config["id"], "name": config["name"], "url": config["url"],
                "rss": config["rss"], "posts": list(posts)}

    def iron_post(self, number, day):
        return blog_post(str(number), title=f"데스틴파워 공모주 청약 정보 {number}", category="기업분석",
                         body=LONG_BODY, blog=self.iron,
                         published=f"2026-11-{day:02d}T09:00:00+09:00")

    def test_iron_config_keeps_four_posts_and_other_blogs_have_no_cap(self):
        self.assertEqual(self.iron.get("max_posts"), 4)
        for blog in update_blog_posts.BLOGS:
            if blog["id"] != "msql":
                self.assertIsNone(blog.get("max_posts"), blog["id"])

    def test_only_the_four_newest_iron_posts_stay_in_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            path.write_text(json.dumps({"posts": {
                str(number): {"title": f"예전 아이언 글 {number}",
                              "url": f"https://blog.naver.com/msql/{number}",
                              "published": f"2026-11-{day:02d}T09:00:00+09:00",
                              "collectedAt": f"2026-11-{day:02d}T10:00:00+09:00",
                              "source": self.iron["name"], "blogId": "msql"}
                for number, day in ((1, 24), (2, 25), (3, 26), (4, 27), (5, 28))}},
                ensure_ascii=False), encoding="utf-8")
            update_blog_posts.update_posts(
                [self.feed("msql", self.iron_post(6, 29))],
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        kept = [post_id for post_id, post in saved["posts"].items() if post.get("blogId") == "msql"]
        self.assertEqual(set(kept), {"3", "4", "5", "6"})
        self.assertEqual(len(kept), 4)
        self.assertEqual(saved["posts"]["6"]["published"], "2026-11-29T09:00:00+09:00")
        self.assertEqual([blog["id"] for blog in saved["blogs"]],
                         ["xuenxu", "soonupp", "next200208", "msql"])

    def test_cap_does_not_touch_other_blogs(self):
        xuenxu = update_blog_posts.blog_config("xuenxu")
        others = [blog_post(str(100 + number), title=f"공모주 청약 정리 {number}", body=LONG_BODY,
                            blog=xuenxu, published=f"2026-11-{day:02d}T09:00:00+09:00")
                  for number, day in enumerate(range(24, 30))]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            update_blog_posts.update_posts(
                [self.feed("xuenxu", *others),
                 self.feed("msql", self.iron_post(1, 24), self.iron_post(2, 25),
                           self.iron_post(3, 26), self.iron_post(4, 27), self.iron_post(5, 28))],
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len([p for p in saved["posts"].values() if p.get("blogId") == "xuenxu"]), 6)
        self.assertEqual(len([p for p in saved["posts"].values() if p.get("blogId") == "msql"]), 4)

    def test_iron_new_post_count_matches_what_is_actually_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "insights.json"
            added = update_blog_posts.update_posts(
                [self.feed("msql", *[self.iron_post(number, day)
                                     for number, day in ((1, 24), (2, 25), (3, 26), (4, 27), (5, 28))])],
                self.now, path, update_blog_posts.summary_writer(None))
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 4)
        self.assertNotIn("1", saved["posts"])
        self.assertIn("5", saved["posts"])


class CollectTest(unittest.TestCase):
    now = dt.datetime(2026, 11, 30, 9, tzinfo=update_blog_posts.KST)

    def test_one_failed_blog_does_not_stop_the_others(self):
        def fake_http(url, *args, **kwargs):
            blog_id = url.rsplit("/", 1)[-1].replace(".xml", "")
            if blog_id == "msql":
                raise RuntimeError("boom")
            number = f"22449697{len(blog_id):04d}"
            raw = FEED.replace("xuenxu", blog_id).replace("224496974071", number)
            return raw.encode("utf-8")

        with (tempfile.TemporaryDirectory() as folder,
              patch.object(update_blog_posts, "http", fake_http)):
            path = Path(folder) / "insights.json"
            added = update_blog_posts.collect(self.now, path)
            saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(added, 3)
        self.assertEqual({post["source"] for post in saved["posts"].values()},
                         {"재테크의 여왕 슈엔슈", "전광석화의 공모주 투자", "안선생"})
        self.assertEqual([blog["id"] for blog in saved["blogs"]],
                         ["xuenxu", "soonupp", "next200208", "msql"])
        self.assertTrue(saved["blogs"][3]["updatedAt"])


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
