"""홈 정적 프리렌더(scripts/prerender_index.py) 테스트.

Run with: python3 -m unittest discover -s scripts -p "test_*.py"

확인 항목
- 평일: 오늘 청약 카드(종목명·공모가·균등 최소증거금·청약기간·환불·주관)와
  `/ipo/{slug}/` 내부 링크, 오늘 상장 카드가 정적 HTML 로 들어간다
- 주말: 다음 주(월~일) 청약 종목만 골라 기간·공모가·증거금·주관·환불일과 링크를 넣는다
- insights.json today/weekly 요약이 #today-insight · #weekly-insight 에 들어간다
- 표식(<!-- PRERENDER:... -->)이 없는 index.html 에는 한 번 만들어 넣고,
  두 번 돌려도 바이트가 같다(멱등 — 워크플로가 하루 두 번 커밋하지 않음)
- 표식 밖 HTML 은 한 글자도 바뀌지 않는다
- 종목명에 HTML 이 섞여도 이스케이프된다
- data.json 이 깨졌으면 index.html 을 건드리지 않는다
"""
import datetime as dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prerender_index as pre  # noqa: E402


def skeleton(marked: bool) -> str:
    """index.html 뼈대 — 프리렌더가 건드릴 자리만 있는 최소본."""
    if marked:
        body = ('<div id="ipo-body">\n'
                '        <!-- PRERENDER:IPO-BODY:START -->old<!-- PRERENDER:IPO-BODY:END -->\n'
                '        </div>')
        today = ('<div id="today-insight" aria-live="polite">'
                 '<!-- PRERENDER:TODAY-INSIGHT:START -->old<!-- PRERENDER:TODAY-INSIGHT:END --></div>')
        weekly = ('<div id="weekly-insight" aria-live="polite">'
                  '<!-- PRERENDER:WEEKLY-INSIGHT:START -->old<!-- PRERENDER:WEEKLY-INSIGHT:END --></div>')
    else:
        body = '<div id="ipo-body"></div>'
        today = '<div id="today-insight" aria-live="polite">인사이트를 불러오고 있어요.</div>'
        weekly = '<div id="weekly-insight" aria-live="polite">인사이트를 불러오고 있어요.</div>'
    return (
        "<!DOCTYPE html><html lang=\"ko\"><head><title>홈</title></head><body>\n"
        "<header class=\"site-head\"><h1>오늘의 공모주 1분 요약</h1></header>\n"
        f"{body}\n{today}\n{weekly}\n"
        '<span id="ben-count">0</span>\n'
        "<footer>꼭 읽어주세요</footer>\n</body></html>\n"
    )


DATA = {
    "date": "2026-12-14",
    "dateLabel": "2026년 12월 14일 월요일",
    "updatedLabel": "09:26",
    "benefits": [
        {"id": "b1", "title": "신규 개설", "category": "securities", "expiresAt": "2026-12-31"},
        {"id": "b2", "title": "끝난 혜택", "category": "securities", "expiresAt": "2026-12-01"},
        {"id": "b3", "title": "단순", "category": "simple", "expiresAt": "2026-12-31"},
        {"id": "b4", "title": "상시", "category": "securities"},
    ],
    "ipo": {
        "date": "2026-12-14",
        "subscribe": [
            {
                "name": "데스틴파워",
                "market": "코스닥",
                "period": "12/11(금) ~ 12/14(월)",
                "brokers": "한국투자증권",
                "refund": "12/16(수)",
                "refundDate": "12/16",
                "closeDate": "2026-12-14",
                "dayBadge": "2일차 · 마감",
                "price": "6,000원",
                "priceNote": "하단 미만 확정",
                "minEqual": {"shares": 20, "deposit": "60,000원", "basis": "20주 · 증거금률 50%"},
            }
        ],
        "listing": {
            "hasListing": True,
            "name": "우리투자스팩1호",
            "code": "0123K0",
            "market": "코스닥",
            "date": "2026-12-14",
            "ipoPrice": "확정 2,000원",
            "openPrice": "2,600원",
            "openChange": "+30.00%",
            "closePrice": "2,450원",
            "closeChange": "+22.50%",
            "brokers": "우리투자증권",
        },
        "next": {"name": "엠디에스코리아", "period": "12/15(화)~12/16(수)",
                 "price": "확정 11,500원", "brokers": "미래에셋증권", "memo": ""},
        "nextListing": {"name": "피지티", "period": "12/24(목)", "price": "확정 19,000원"},
        "upcoming": {
            "subscribe": [
                {"name": "데스틴파워", "start": "2026-12-11", "end": "2026-12-14",
                 "price": "확정 6,000원", "minShares": 20, "brokers": "한국투자증권",
                 "market": "코스닥", "refund": "2026-12-16"},
                {"name": "엠디에스코리아", "start": "2026-12-15", "end": "2026-12-16",
                 "price": "확정 11,500원", "minShares": 20, "brokers": "미래에셋증권",
                 "market": "코스닥", "refund": "2026-12-18"},
                {"name": "제논", "start": "2026-12-15", "end": "2026-12-16",
                 "price": "확정 8,000원", "minShares": 20, "brokers": "삼성증권",
                 "market": "코스닥", "refund": "2026-12-18"},
                {"name": "피지티", "start": "2026-12-17", "end": "2026-12-18",
                 "price": "희망 18,000~20,000원", "minShares": 20,
                 "brokers": "한국투자증권 · 유안타증권", "market": "코스닥",
                 "refund": "2026-12-22"},
                {"name": "BNK스팩4호", "start": "2027-01-11", "end": "2027-01-12",
                 "price": "희망 2,000원", "brokers": "BNK투자증권", "market": "코스닥",
                 "refund": "2027-01-14", "spac": True},
            ]
        },
        "source": {"label": "38커뮤니케이션 공모주 일정", "url": "https://www.38.co.kr/html/fund/index.htm?o=k"},
    },
}

INSIGHTS = {
    "today": {"overview": "동시 청약 두 종목의 수요예측을 비교했습니다.",
              "common": "선별 대응 의견이 많았습니다.",
              "contrasting": "제논은 패스와 소액 참여로 갈렸습니다.",
              "writtenAt": "2026-12-14T10:31:53+09:00",
              "videoIds": [], "postIds": []},
    "weekly": {"overview": "이번 주는 수요예측 양극화가 주제였습니다.",
               "writtenAt": "2026-12-14T10:31:53+09:00",
               "videoIds": [], "postIds": []},
}

SLUGS = {
    "데스틴파워": "deseutinpawo",
    "엠디에스코리아": "emdieseukoria",
    "제논": "jenon",
    "피지티": "pijiti",
    "우리투자스팩1호": "uritujaseupaek1ho",
}


class PrerenderTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="prerender-"))
        (self.root / "ipo").mkdir()
        self.write_json("data.json", DATA)
        self.write_json("insights.json", INSIGHTS)
        self.write_json("ipo/slugs.json", SLUGS)
        (self.root / "index.html").write_text(skeleton(marked=False), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_json(self, name, payload):
        (self.root / name).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    def index(self):
        return (self.root / "index.html").read_text(encoding="utf-8")

    # ── 평일 ──────────────────────────────────────────────
    def test_weekday_cards_and_links(self):
        stats = pre.prerender(self.root, dt.date(2026, 12, 14))
        self.assertTrue(stats["ok"], stats)
        self.assertFalse(stats["weekend"])
        html = self.index()
        self.assertIn('href="/ipo/deseutinpawo/"', html)          # 오늘 청약 종목 → 상세 페이지
        self.assertIn("데스틴파워", html)
        self.assertIn("<b>6,000원</b>", html)                     # 공모가('확정' 제거)
        self.assertIn("60,000원", html)                           # 균등 최소증거금
        self.assertIn("20주", html)                               # 최소 청약 주수
        self.assertIn("12/11(금)~12/14(월)", html)                # 청약 기간
        self.assertIn("12/16(수)", html)                          # 환불일
        self.assertIn("한국투자증권", html)                       # 주관사
        self.assertIn("오늘 청약 2일차 · 마감", html)
        # 오늘 상장 카드
        self.assertIn('href="/ipo/uritujaseupaek1ho/"', html)
        self.assertIn("2,450원", html)                            # 종가를 큰 가격으로
        self.assertIn("+22.50%", html)
        self.assertIn("확정 2,000원", html)                       # 공모가
        self.assertIn("오늘 상장", html)
        # 다음 청약 띠
        self.assertIn("다음 청약", html)
        self.assertIn('href="/ipo/emdieseukoria/"', html)
        self.assertIn("출처", html)

    def test_weekend_shows_next_week_only(self):
        stats = pre.prerender(self.root, dt.date(2026, 12, 12))   # 토요일
        self.assertTrue(stats["weekend"])
        html = self.index()
        self.assertIn("주말 휴장", html)
        self.assertIn("다음 주 청약 미리보기", html)
        # 다음 주(12/14~12/18) 종목 3건 — 데스틴파워(이번 주 시작)와 BNK스팩4호(1월)는 빠집니다
        self.assertIn('href="/ipo/emdieseukoria/"', html)
        self.assertIn('href="/ipo/jenon/"', html)
        self.assertIn('href="/ipo/pijiti/"', html)
        self.assertNotIn('href="/ipo/deseutinpawo/"', html)
        self.assertIn("다음 주 청약 <b class=\"wk-cnt\">3건</b>", html)
        self.assertIn("12/15(화)~12/16(수)", html)
        self.assertIn("환불 12/18(금)", html)
        self.assertIn("균등 11.5만원", html)                      # 확정가 기준 증거금
        self.assertIn("균등 약 20만원", html)                     # 희망가 상단 기준 — '약' 표시
        self.assertIn("다음 주 균등 최소증거금 피크", html)

    # ── 인사이트 ─────────────────────────────────────────
    def test_insight_summaries(self):
        pre.prerender(self.root, dt.date(2026, 12, 14))
        html = self.index()
        self.assertIn("동시 청약 두 종목의 수요예측을 비교했습니다.", html)
        self.assertIn("공통 의견", html)
        self.assertIn("상반된 의견", html)
        self.assertIn("이번 주는 수요예측 양극화가 주제였습니다.", html)
        self.assertIn('<time datetime="2026-12-14T10:31:53+09:00">2026. 12. 14. 오전 10:31</time>', html)

    def test_benefit_count_skips_expired(self):
        pre.prerender(self.root, dt.date(2026, 12, 14))
        self.assertIn('<span id="ben-count">2</span>', self.index())

    # ── 멱등·표식 ────────────────────────────────────────
    def test_idempotent_and_marks_inserted(self):
        first = pre.prerender(self.root, dt.date(2026, 12, 14))
        self.assertTrue(first["changed"])
        self.assertEqual(first["ipo"], "inserted")
        before = self.index()
        self.assertIn("<!-- PRERENDER:IPO-BODY:START -->", before)
        second = pre.prerender(self.root, dt.date(2026, 12, 14))
        self.assertFalse(second["changed"], "두 번째 실행은 파일을 바꾸지 않아야 합니다")
        self.assertEqual(before, self.index())

    def test_keeps_rest_of_page(self):
        before = self.index()
        pre.prerender(self.root, dt.date(2026, 12, 14))
        after = self.index()
        self.assertIn("<header class=\"site-head\"><h1>오늘의 공모주 1분 요약</h1></header>", after)
        self.assertIn("<footer>꼭 읽어주세요</footer>", after)
        self.assertTrue(after.startswith(before.split("<div id=\"ipo-body\">")[0]))

    def test_escapes_names(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["subscribe"][0]["name"] = "<script>alert(1)</script>"
        self.write_json("data.json", data)
        pre.prerender(self.root, dt.date(2026, 12, 14))
        html = self.index()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_unknown_name_is_not_linked(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["subscribe"][0]["name"] = "페이지없는종목"
        self.write_json("data.json", data)
        pre.prerender(self.root, dt.date(2026, 12, 14))
        html = self.index()
        self.assertIn("페이지없는종목", html)
        self.assertNotIn('href="/ipo/pageseopneunjongmok/"', html)

    # ── 실패 시 보존 ─────────────────────────────────────
    def test_broken_data_keeps_index(self):
        (self.root / "data.json").write_text("{ 깨진 json", encoding="utf-8")
        before = self.index()
        with self.assertRaises(RuntimeError):
            pre.prerender(self.root, dt.date(2026, 12, 14))
        self.assertEqual(before, self.index())

    def test_weekday_without_items(self):
        data = json.loads(json.dumps(DATA))
        data["ipo"]["subscribe"] = []
        data["ipo"]["listing"] = {"hasListing": False, "body": "다음은 12/16(수) 피지티"}
        self.write_json("data.json", data)
        pre.prerender(self.root, dt.date(2026, 12, 15))
        html = self.index()
        self.assertIn("오늘은 청약하는 공모주가 없어요", html)
        self.assertIn("다음 상장", html)
        self.assertIn("12/16(수) 피지티", html)


if __name__ == "__main__":
    unittest.main()
