"""종목별 SEO 페이지 생성기 테스트.

Run with python3 -m unittest discover -s scripts -p "test_*.py"
"""
import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_ipo_pages as gen

REF = dt.date(2026, 12, 2)

DATA = {
    "date": "2026-12-02",
    "ipo": {
        "date": "2026-12-02",
        "updatedAt": "2026-12-02T07:45:00+09:00",
        "updatedLabel": "07:45",
        "subscribe": [
            {
                "name": "엔키화이트햇",
                "market": "코스닥 · 오펜시브 보안",
                "dayBadge": "2일차 · 마감",
                "price": "16,500원",
                "priceNote": "밴드 상단 확정",
                "period": "12/1(화) ~ 12/2(수)",
                "brokers": "신영증권",
                "refund": "12/04(금)",
                "listing": "12/11(금) 예정",
                "minEqual": {"shares": "50주", "deposit": "412,500원",
                             "basis": "신영증권 최소 50주 × 16,500원 × 증거금률 50%"},
                "closeDate": "2026-12-02",
                "ipoPrice": "16,500원",
                "lockupRate": "1.78%",
                "marketCap": "1,749억",
                "minSubscription": "50주 / 412,500원",
                "fee": "2,000원",
                "equalShares": "21.3만 주",
                "fullSubscription": "1억 4,025만 원",
                "refundDate": "12/04",
                "listingDate": "12/11",
                "opinion": "균등만 청약 · 비례 패스",
            },
            {
                "name": "우리투자스팩1호",
                "market": "코스닥 · 스팩(기업인수목적)",
                "dayBadge": "1일차",
                "price": "2,000원",
                "priceNote": "단일가 확정",
                "period": "12/2(수) ~ 12/3(목)",
                "brokers": "우리투자증권",
                "refund": "12/07(월)",
                "listing": "12/14(월) 예정",
                "minEqual": {"shares": "100주", "deposit": "200,000원",
                             "basis": "우리투자증권 최소 100주 × 2,000원 × 증거금률 100%(스팩)"},
                "closeDate": "2026-12-03",
                "ipoPrice": "2,000원",
                "lockupRate": "0.00%",
                "refundDate": "12/07",
                "listingDate": "12/14",
            },
        ],
        "cancelled": [{"name": "에이엔에이치스트럭쳐", "cancelledDate": "2026-11-26",
                       "reason": "수요예측 결과에 따른 공모 철회"}],
        "listing": {"hasListing": False},
        "next": {"name": "이노보테라퓨틱스", "period": "12/7(월)~12/8(화)",
                 "price": "희망 20,000~24,000원", "brokers": "한국투자증권",
                 "closeDate": "2026-12-08", "ipoPrice": "희망 20,000~24,000원",
                 "minShares": 20, "refundDate": "12/10", "listingDate": ""},
        "nextListing": {"name": "신영스팩12호", "period": "12/3(목)", "price": "확정 2,000원",
                        "brokers": "신영증권", "memo": "목요일 상장"},
        "upcoming": {
            "subscribe": [
                {"name": "엔키화이트햇", "start": "2026-12-01", "end": "2026-12-02",
                 "price": "확정 16,500원", "minShares": 50, "brokers": "신영증권",
                 "market": "코스닥", "refund": "2026-12-04"},
                {"name": "우리투자스팩1호", "start": "2026-12-02", "end": "2026-12-03",
                 "price": "확정 2,000원", "minShares": 100, "brokers": "우리투자증권",
                 "market": "코스닥", "refund": "2026-12-07", "spac": True},
                {"name": "씨아이에스케미칼", "start": "2027-01-21", "end": "2027-01-22",
                 "price": "희망 5,000~6,000원", "minShares": 10, "brokers": "KB증권",
                 "market": "코스닥", "refund": "2026-12-15"},
                {"name": "범한메카텍(구.두산메카텍)", "start": "2026-12-17", "end": "2026-12-18",
                 "price": "희망 22,800~28,000원", "brokers": "NH투자증권", "market": ""},
            ],
            "listing": [{"name": "신영스팩12호", "date": "2026-12-03", "price": "확정 2,000원",
                         "brokers": "신영증권", "market": ""}],
        },
    },
}

INSIGHTS = {
    "videos": {
        "abc123": {"title": "[오늘의 공모주] 엔키화이트햇 (정보보안 테마가 살렸다!)",
                   "channelTitle": "공모주 한잔", "published": "2026-11-30T01:00:00+00:00",
                   "summary": ["공모가는 밴드 상단 16,500원으로 확정", "유통 물량 부담"]},
        "zzz999": {"title": "코스피 마감 시황", "channelTitle": "다른 채널",
                   "published": "2026-12-01T01:00:00+00:00", "summary": []},
    },
    "posts": {
        "224496974071": {"title": "12월 첫째주 금융 재테크 일정",
                         "published": "2026-11-29T15:31:47+09:00",
                         "url": "https://blog.naver.com/xuenxu/224496974071",
                         "summary": ["엔키화이트햇 청약이 예정되어 있습니다."]},
    },
}


def records(data=None, ref=None):
    recs, ref_day, ipo = gen.build_records(data or DATA, ref=ref)
    return {r["name"]: r for r in recs}, ref_day, ipo


class SlugTest(unittest.TestCase):
    def test_hangul_romanized(self):
        self.assertEqual(gen.slugify("엔키화이트햇"), "enkihwaiteuhaet")
        self.assertEqual(gen.slugify("우리투자스팩1호"), "uritujaseupaek1ho")

    def test_latin_and_digits_kept(self):
        self.assertEqual(gen.slugify("KTE"), "kte")

    def test_punctuation_becomes_dash(self):
        self.assertEqual(gen.slugify("범한메카텍(구.두산메카텍)"),
                         "beomhanmekatek-gu-dusanmekatek")

    def test_spaces_and_symbols(self):
        self.assertEqual(gen.slugify("  아이  스팩 3호 "), "ai-seupaek-3ho")

    def test_ascii_only(self):
        for name in ("엔키화이트햇", "씨아이에스케미칼", "피지티 스팩"):
            self.assertTrue(gen.slugify(name).isascii())

    def test_empty_fallback(self):
        self.assertEqual(gen.slugify(""), "stock")
        self.assertEqual(gen.slugify("!!!"), "stock")


class DateTest(unittest.TestCase):
    def test_iso_and_short(self):
        self.assertEqual(gen.parse_day("2026-12-04"), dt.date(2026, 12, 4))
        self.assertEqual(gen.parse_day("12/04(금)", REF), dt.date(2026, 12, 4))
        self.assertEqual(gen.parse_day("12/04", REF), dt.date(2026, 12, 4))

    def test_year_rollover(self):
        self.assertEqual(gen.parse_day("1/5", REF), dt.date(2027, 1, 5))

    def test_period(self):
        self.assertEqual(gen.parse_period("12/1(화) ~ 12/2(수)", REF),
                         (dt.date(2026, 12, 1), dt.date(2026, 12, 2)))
        self.assertEqual(gen.parse_period("12/7(월)~12/8(화)", REF),
                         (dt.date(2026, 12, 7), dt.date(2026, 12, 8)))


class RecordTest(unittest.TestCase):
    def test_all_sources_collected(self):
        recs, ref, _ = records()
        self.assertEqual(ref, REF)
        self.assertEqual(set(recs), {"엔키화이트햇", "우리투자스팩1호", "이노보테라퓨틱스",
                                     "씨아이에스케미칼", "범한메카텍(구.두산메카텍)",
                                     "신영스팩12호", "에이엔에이치스트럭쳐"})

    def test_subscribe_values_win(self):
        recs, _, _ = records()
        rec = recs["엔키화이트햇"]
        self.assertEqual(rec["price"], "16,500원")
        self.assertEqual(rec["price_note"], "밴드 상단 확정")
        self.assertEqual(rec["brokers"], "신영증권")
        self.assertEqual(rec["market"], "코스닥")
        self.assertEqual(rec["sector"], "오펜시브 보안")
        self.assertEqual(rec["lockup"], "1.78%")

    def test_status_live_and_close(self):
        recs, _, _ = records()
        self.assertEqual(recs["엔키화이트햇"]["status"]["key"], "live")
        self.assertEqual(recs["엔키화이트햇"]["status"]["sub"], "2일차 · 마감")
        self.assertEqual(recs["우리투자스팩1호"]["status"]["key"], "live")
        self.assertEqual(recs["우리투자스팩1호"]["status"]["sub"], "1일차")

    def test_last_day_badge(self):
        recs, _, _ = records(ref=dt.date(2026, 12, 3))
        self.assertIn("마감", recs["우리투자스팩1호"]["status"]["sub"])

    def test_status_soon_and_listing(self):
        recs, _, _ = records()
        self.assertEqual(recs["이노보테라퓨틱스"]["status"]["label"], "청약 예정")
        self.assertEqual(recs["신영스팩12호"]["status"]["label"], "상장 예정")
        self.assertEqual(recs["신영스팩12호"]["status"]["sub"], "D-1")

    def test_cancelled(self):
        recs, _, _ = records()
        rec = recs["에이엔에이치스트럭쳐"]
        self.assertEqual(rec["status"]["key"], "cancel")
        self.assertIn("철회", rec["status"]["sub"])

    def test_period_normalized(self):
        recs, _, _ = records()
        self.assertEqual(recs["이노보테라퓨틱스"]["period_label"], "12/7(월) ~ 12/8(화)")
        self.assertEqual(recs["엔키화이트햇"]["refund_label"], "12/4(금)")
        self.assertEqual(recs["엔키화이트햇"]["listing_label"], "12/11(금) 예정")

    def test_refund_before_subscription_dropped(self):
        # 38 표에 환불일이 청약보다 앞서 적힌 종목 — 모순되는 값은 화면에서 뺍니다
        recs, _, _ = records()
        self.assertEqual(recs["씨아이에스케미칼"]["refund_label"], "")

    def test_old_status_by_reference_date(self):
        recs, _, _ = records(ref=dt.date(2026, 12, 20))
        self.assertEqual(recs["엔키화이트햇"]["status"]["key"], "listed")
        self.assertEqual(recs["우리투자스팩1호"]["status"]["key"], "listed")


class DepositTest(unittest.TestCase):
    def test_confirmed_from_min_equal(self):
        recs, _, _ = records()
        dep = recs["엔키화이트햇"]["deposit"]
        self.assertEqual(dep["label"], "412,500원")
        self.assertEqual(dep["shares_label"], "50주")
        self.assertTrue(dep["confirmed"])

    def test_spac_rate_100(self):
        recs, _, _ = records()
        dep = recs["우리투자스팩1호"]["deposit"]
        self.assertEqual(dep["amount"], 200000)
        self.assertTrue(dep["spac"])

    def test_band_price_estimated(self):
        recs, _, _ = records()
        dep = recs["이노보테라퓨틱스"]["deposit"]
        self.assertEqual(dep["amount"], 240000)          # 상단 24,000 × 20주 × 50%
        self.assertTrue(dep["label"].startswith("약 "))

    def test_missing_shares_uses_ten(self):
        recs, _, _ = records()
        dep = recs["범한메카텍(구.두산메카텍)"]["deposit"]
        self.assertEqual(dep["amount"], 140000)          # 상단 28,000 × 10주 × 50%
        self.assertEqual(dep["shares_label"], "10주 추정")

    def test_listing_only_without_shares_has_no_deposit(self):
        recs, _, _ = records()
        self.assertIsNone(recs["신영스팩12호"]["deposit"])


class RenderTest(unittest.TestCase):
    def setUp(self):
        recs, ref, ipo = gen.build_records(DATA)
        self.recs = {r["name"]: r for r in recs}
        self.ref, self.ipo = ref, ipo
        self.related = recs

    def page(self, name="엔키화이트햇", insights=None):
        rec = self.recs[name]
        return gen.render_page(rec, self.ref, self.ipo, self.related,
                               insights if insights is not None
                               else gen.matching_insights(INSIGHTS, name))

    def test_title_format(self):
        html = self.page()
        self.assertIn("<title>엔키화이트햇 공모주 청약 일정·최소 증거금·환불일 | 마이돈</title>", html)

    def test_description_has_terms(self):
        html = self.page()
        desc = re.search(r'<meta name="description" content="([^"]*)"', html).group(1)
        for token in ("신영증권", "16,500원", "412,500원", "12/4(금)"):
            self.assertIn(token, desc)
        # 값 나열이 끝나면 문장이 끊겨야 합니다(불릿 나열이 서술어와 붙지 않게)
        self.assertRegex(desc, r"\.\s*[가-힣]")
        self.assertNotIn("예정 균등", desc)

    def test_canonical_and_og(self):
        html = self.page()
        url = "https://ipo.mydon.kr/ipo/enkihwaiteuhaet/"
        self.assertIn(f'<link rel="canonical" href="{url}">', html)
        self.assertIn(f'<meta property="og:url" content="{url}">', html)
        self.assertIn('<meta property="og:image" content="https://ipo.mydon.kr/banner.png">', html)
        self.assertIn('og:title', html)
        self.assertIn('og:description', html)

    def test_json_ld(self):
        html = self.page()
        block = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
        ld = json.loads(block)
        types = [node["@type"] for node in ld["@graph"]]
        self.assertIn("WebPage", types)
        self.assertIn("BreadcrumbList", types)
        self.assertIn("FAQPage", types)
        faq = [n for n in ld["@graph"] if n["@type"] == "FAQPage"][0]
        questions = [q["name"] for q in faq["mainEntity"]]
        self.assertTrue(any("최소 청약 증거금" in q for q in questions))

    def test_back_links(self):
        html = self.page()
        self.assertGreaterEqual(html.count('href="https://ipo.mydon.kr/"'), 2)
        self.assertIn("← 오늘 전체 공모주 브리핑 보기", html)

    def test_status_and_values(self):
        html = self.page()
        self.assertIn("청약 진행 중", html)
        self.assertIn("412,500원", html)
        self.assertIn("12/11(금) 예정", html)
        self.assertIn("의무보유확약", html)

    def test_disclaimer(self):
        html = self.page()
        self.assertIn("투자 권유가 아닙니다", html)

    def test_insight_matched(self):
        html = self.page()
        self.assertIn("관련 영상·블로그 요약", html)
        self.assertIn("정보보안 테마가 살렸다", html)
        self.assertIn("https://www.youtube.com/watch?v=abc123", html)
        self.assertNotIn("코스피 마감 시황", html)

    def test_no_insight_when_unmatched(self):
        html = self.page("이노보테라퓨틱스", insights=gen.matching_insights(INSIGHTS, "이노보테라퓨틱스"))
        self.assertNotIn("관련 영상·블로그 요약", html)

    def test_confirmed_only_no_empty_rows(self):
        html = self.page("이노보테라퓨틱스")
        # 값이 없는 항목은 라벨 자체가 나오지 않습니다(추정 금지)
        self.assertNotIn("기관 경쟁률", html)
        self.assertNotIn("시가총액", html)

    def test_no_personal_info(self):
        html = self.page()
        for token in ("야탑", "이매", "푸르니", "쌍둥이", "판교", "가족", "010-"):
            self.assertNotIn(token, html)

    def test_cancelled_page(self):
        html = self.page("에이엔에이치스트럭쳐")
        self.assertIn("청약 철회", html)
        self.assertIn("수요예측 결과에 따른 공모 철회", html)
        self.assertNotIn("최소 증거금은", html)

    def test_related_links(self):
        html = self.page()
        self.assertIn('href="/ipo/uritujaseupaek1ho/"', html)
        self.assertNotIn('href="/ipo/enkihwaiteuhaet/"', html)


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_path = self.root / "data.json"
        self.insights_path = self.root / "insights.json"
        self.data_path.write_text(json.dumps(DATA, ensure_ascii=False), encoding="utf-8")
        self.insights_path.write_text(json.dumps(INSIGHTS, ensure_ascii=False), encoding="utf-8")
        self.out = self.root / "ipo"
        self.sitemap = self.root / "sitemap.xml"

    def tearDown(self):
        self.tmp.cleanup()

    def run_gen(self, dry_run=False):
        return gen.generate(str(self.data_path), str(self.out), str(self.sitemap),
                            str(self.insights_path), dry_run)

    def test_writes_pages_and_sitemap(self):
        result = self.run_gen()
        self.assertEqual(result["written"], 7)
        page = self.out / "enkihwaiteuhaet" / "index.html"
        self.assertTrue(page.is_file())
        xml = self.sitemap.read_text(encoding="utf-8")
        self.assertIn("<loc>https://ipo.mydon.kr/</loc>", xml)
        self.assertIn("<loc>https://ipo.mydon.kr/ipo/enkihwaiteuhaet/</loc>", xml)
        self.assertIn("<loc>https://ipo.mydon.kr/about/</loc>", xml)
        self.assertIn("<loc>https://ipo.mydon.kr/privacy/</loc>", xml)
        self.assertEqual(xml.count("<url>"), 10)
        self.assertIn("<lastmod>2026-12-02</lastmod>", xml)

    def test_idempotent(self):
        self.run_gen()
        before = (self.out / "enkihwaiteuhaet" / "index.html").read_text(encoding="utf-8")
        result = self.run_gen()
        self.assertEqual(result["written"], 0)
        self.assertEqual(result["kept"], 7)
        self.assertFalse(result["sitemap"])
        self.assertEqual(before, (self.out / "enkihwaiteuhaet" / "index.html").read_text(encoding="utf-8"))

    def test_history_kept_and_listed(self):
        old_dir = self.out / "oldsrock"
        old_dir.mkdir(parents=True)
        old_page = old_dir / "index.html"
        old_page.write_text(
            '<html><head><meta name="mydon:data-date" content="2026-11-20"></head>'
            "<body>옛 종목</body></html>", encoding="utf-8")
        self.run_gen()
        self.assertTrue(old_page.is_file(), "과거 종목 페이지가 지워지면 안 됩니다")
        xml = self.sitemap.read_text(encoding="utf-8")
        self.assertIn("<loc>https://ipo.mydon.kr/ipo/oldsrock/</loc>", xml)
        block = re.search(r"<url>\s*<loc>https://ipo.mydon.kr/ipo/oldsrock/</loc>(.*?)</url>", xml, re.S)
        self.assertIn("<lastmod>2026-11-20</lastmod>", block.group(1))

    def test_sitemap_keeps_root_lastmod_newer(self):
        self.sitemap.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://ipo.mydon.kr/</loc><lastmod>2026-12-05</lastmod></url></urlset>",
            encoding="utf-8")
        self.run_gen()
        xml = self.sitemap.read_text(encoding="utf-8")
        self.assertIn("<lastmod>2026-12-05</lastmod>", xml)

    def test_empty_data_writes_nothing(self):
        self.data_path.write_text(json.dumps({"ipo": {}}, ensure_ascii=False), encoding="utf-8")
        result = self.run_gen()
        self.assertEqual(result["records"], 0)
        self.assertFalse((self.out / "enkihwaiteuhaet").exists())

    def test_slug_collision_suffixed(self):
        data = json.loads(json.dumps(DATA))
        for name in ("KTE", "kte"):
            data["ipo"]["upcoming"]["subscribe"].append(
                {"name": name, "start": "2026-12-20", "end": "2026-12-21",
                 "price": "확정 1,000원", "minShares": 10, "brokers": "테스트증권"})
        self.data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.run_gen()
        self.assertTrue((self.out / "kte" / "index.html").is_file())
        self.assertTrue((self.out / "kte-2" / "index.html").is_file())

    def test_historical_page_not_overwritten_by_name_collision(self):
        # 남아 있는 과거 페이지의 slug 를 다른 종목이 차지하면 번호를 붙여 옛 URL 을 지킨다
        old_dir = self.out / "kte"
        old_dir.mkdir(parents=True)
        old_page = old_dir / "index.html"
        old_page.write_text(
            '<html><head><meta name="mydon:data-date" content="2026-11-10">'
            '<meta name="mydon:stock" content="케이티이"></head><body>옛 종목</body></html>',
            encoding="utf-8")
        data = json.loads(json.dumps(DATA))
        data["ipo"]["upcoming"]["subscribe"].append(
            {"name": "KTE", "start": "2026-12-20", "end": "2026-12-21",
             "price": "확정 1,000원", "minShares": 10, "brokers": "테스트증권"})
        self.data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.run_gen()
        self.assertIn("옛 종목", old_page.read_text(encoding="utf-8"))
        self.assertTrue((self.out / "kte-2" / "index.html").is_file())

    def test_dry_run_writes_nothing(self):
        result = self.run_gen(dry_run=True)
        self.assertEqual(result["written"], 7)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.sitemap.exists())

    def test_slugs_map_matches_folders(self):
        """화면(app.js)이 카드 공유에 쓰는 종목명 → slug 표가 실제 폴더와 같아야 합니다."""
        result = self.run_gen()
        self.assertTrue(result["slugs"])
        slugs = json.loads((self.out / "slugs.json").read_text(encoding="utf-8"))
        self.assertEqual(slugs["엔키화이트햇"], "enkihwaiteuhaet")
        self.assertEqual(slugs["범한메카텍(구.두산메카텍)"], "beomhanmekatek-gu-dusanmekatek")
        self.assertEqual(len(slugs), result["records"])
        for name, slug in slugs.items():
            self.assertEqual(slug, gen.slugify(name))
            self.assertTrue((self.out / slug / "index.html").is_file(), name)
        # 이름·폴더 모두 1:1 — 표가 어긴 종목이 생기면 404 가 나므로
        self.assertEqual(len(slugs), len(set(slugs.values())))
        # 같은 data.json 이면 바이트 그대로 (불필요한 커밋 없음)
        result = self.run_gen()
        self.assertFalse(result["slugs"])

    def test_slugs_map_follows_collision_suffix(self):
        """로마자가 겹쳐 '-2' 가 붙은 폴더도 표에 그대로 들어갑니다."""
        data = json.loads(json.dumps(DATA))
        for name in ("KTE", "kte"):
            data["ipo"]["upcoming"]["subscribe"].append(
                {"name": name, "start": "2026-12-20", "end": "2026-12-21",
                 "price": "확정 1,000원", "minShares": 10, "brokers": "테스트증권"})
        self.data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.run_gen()
        slugs = json.loads((self.out / "slugs.json").read_text(encoding="utf-8"))
        got = {slugs["KTE"], slugs["kte"]}
        self.assertEqual(got, {"kte", "kte-2"})
        for slug in got:
            self.assertTrue((self.out / slug / "index.html").is_file())

    def test_slugs_map_keeps_history_names(self):
        """과거 종목도 표에 남겨 어제 상장 종목 카드가 404 나지 않게 합니다."""
        old_dir = self.out / "oldsrock"
        old_dir.mkdir(parents=True)
        (old_dir / "index.html").write_text(
            '<html><head><meta name="mydon:data-date" content="2026-11-20">'
            '<meta name="mydon:stock" content="옛종목"></head><body>옛 종목</body></html>',
            encoding="utf-8")
        self.run_gen()
        slugs = json.loads((self.out / "slugs.json").read_text(encoding="utf-8"))
        self.assertEqual(slugs["옛종목"], "oldsrock")


if __name__ == "__main__":
    unittest.main()
