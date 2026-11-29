"""공모주 시장 수급 온도계 단위 테스트 (네트워크 없음).

Run with python3 -m unittest discover -s scripts -p "test_*.py"
"""

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_market

KST = fetch_market.KST
TODAY = dt.date(2026, 11, 30)


def row(name, date, ipo, open_price, open_change, close=None, close_change=None, spac=None):
    """market.json listings[] 한 행(38 표를 거친 저장 형태)."""
    return {
        "name": name, "date": date, "ipoPrice": ipo, "open": open_price,
        "openChange": open_change, "close": close,
        "closeChange": close_change if close_change is not None else fetch_market._change_pct(close, ipo),
        "spac": (fetch_market.SPAC.search(name) is not None or ipo == 2000) if spac is None else spac,
    }


# §3.4 14일 창 픽스처 (11/16~11/30) — 유캐스트는 당일 상장으로 시초가 미확정
D14_ROWS = [
    row("유캐스트", "2026-11-30", 19000, None, None, None),
    row("엠비디", "2026-11-24", 7000, 5930, -15.29, 4230),
    row("하나에어로다이내믹스", "2026-11-20", 5700, 10130, 77.72, 6050),
    row("에이엘로봇", "2026-11-18", 17600, 15100, -14.2, 13320),
    row("옵토닉스", "2026-11-17", 12000, 31000, 158.33, 18170),
    row("영광와이케이엠씨", "2026-11-16", 11000, 16170, 47.0, 9200),
]

# §3.4 30일 창 픽스처 (10/31~11/30) — 아이엠스팩1호 1건 제외, 래블업 보합
D30_ROWS = D14_ROWS + [
    row("넥스아이", "2026-11-12", 8000, 7620, -4.75, 4810),
    row("바로팜", "2026-11-11", 16400, 16000, -2.44, 11780),
    row("동원파츠", "2026-11-10", 26500, 51100, 92.83, 29400),
    row("아이엠스팩1호", "2026-11-04", 2000, 2580, 29.0, 1861),
    row("이에스티", "2026-11-04", 12400, 15890, 28.15, 9940),
    row("래블업", "2026-11-03", 19000, 19000, 0.0, 14170),
    row("영광(구.영광공작소)", "2026-11-02", 17000, 21350, 25.59, 21500),
]

KOSDAQ_ROWS = [
    {"date": "2026-11-27", "close": 708.99, "dayChange": 8.13},
    {"date": "2026-11-26", "close": 655.71, "dayChange": 0.78},
    {"date": "2026-11-25", "close": 650.64, "dayChange": -2.29},
    {"date": "2026-11-24", "close": 665.88, "dayChange": 4.79},
    {"date": "2026-11-23", "close": 635.45, "dayChange": -1.58},
    {"date": "2026-11-20", "close": 645.68, "dayChange": -5.71},
    {"date": "2026-11-19", "close": 684.81, "dayChange": 3.32},
]
KOSPI_ROWS = [
    {"date": "2026-11-27", "close": 4915.68, "dayChange": 4.34},
    {"date": "2026-11-26", "close": 4711.21, "dayChange": 0.29},
    {"date": "2026-11-25", "close": 4697.51, "dayChange": -6.16},
    {"date": "2026-11-24", "close": 5012.56, "dayChange": 6.32},
    {"date": "2026-11-23", "close": 4714.51, "dayChange": -1.13},
    {"date": "2026-11-20", "close": 4869.96, "dayChange": 1.02},
    {"date": "2026-11-19", "close": 4820.1, "dayChange": -0.4},
]


def fake_index(code):
    return KOSDAQ_ROWS if code == "KOSDAQ" else KOSPI_ROWS


def nw_row(name, date, ipo, open_price, open_change, close):
    """38 표가 주는 형태(문자열 그대로)."""
    def num(v):
        return "-" if v is None else str(v)
    return {
        "name": name, "date": date, "ipoPrice": num(ipo),
        "open": num(open_price),
        "openChange": "%" if open_change is None else f"{open_change}%",
        "close": "-" if close is None else close,
    }


class ParseNumTest(unittest.TestCase):
    def test_parse_num(self):
        p = fetch_market.parse_num
        self.assertEqual(p("4,915.68"), 4915.68)
        self.assertEqual(p("-15.29%"), -15.29)
        self.assertEqual(p("0%"), 0.0)
        self.assertEqual(p("31,000"), 31000.0)
        self.assertIsNone(p("상장"))
        self.assertIsNone(p("-"))
        self.assertIsNone(p("%"))
        self.assertIsNone(p("예정"))
        self.assertIsNone(p(""))
        self.assertIsNone(p(None))


class IndexBlockTest(unittest.TestCase):
    def test_five_day(self):
        now = dt.datetime(2026, 11, 30, 0, 16, tzinfo=KST)
        block = fetch_market.index_block("KOSDAQ", KOSDAQ_ROWS, now)
        self.assertEqual(block["asOf"], "2026-11-27")
        self.assertEqual(block["close"], 708.99)
        self.assertEqual(block["fiveDay"], 9.81)
        self.assertEqual(block["dayChange"], 8.13)
        self.assertEqual(block["name"], "코스닥")
        self.assertEqual(len(block["history"]), 7)

    def test_intraday_row_dropped(self):
        rows = [{"date": "2026-11-30", "close": 999.0, "dayChange": 5.0}] + KOSDAQ_ROWS
        block = fetch_market.index_block("KOSDAQ", rows,
                                        dt.datetime(2026, 11, 30, 11, 0, tzinfo=KST))
        self.assertEqual(block["asOf"], "2026-11-27")
        self.assertEqual(block["fiveDay"], 9.81)

    def test_closed_row_kept(self):
        rows = [{"date": "2026-11-30", "close": 712.34, "dayChange": 0.47}] + KOSDAQ_ROWS
        block = fetch_market.index_block("KOSDAQ", rows,
                                        dt.datetime(2026, 11, 30, 16, 13, tzinfo=KST))
        self.assertEqual(block["asOf"], "2026-11-30")
        # 당일 행을 넣으면 5거래일 전은 11/23(635.45) — 11/24부터 세는 5거래일.
        self.assertEqual(block["fiveDay"], round((712.34 / 635.45 - 1) * 100, 2))

    def test_short_history_has_no_five_day(self):
        block = fetch_market.index_block("KOSPI", KOSPI_ROWS[:4],
                                        dt.datetime(2026, 11, 30, 16, 13, tzinfo=KST))
        self.assertIsNone(block["fiveDay"])


class WindowStatsTest(unittest.TestCase):
    def test_fourteen_days(self):
        stats = fetch_market.window_stats(D14_ROWS, 14, TODAY)
        self.assertEqual(stats["n"], 5)
        self.assertEqual(stats["wins"], 3)
        self.assertEqual(stats["flat"], 0)
        self.assertEqual(stats["winRate"], 60)
        self.assertEqual(stats["medianOpen"], 47.0)
        self.assertEqual(stats["avgOpen"], 50.71)
        self.assertEqual(stats["closeN"], 5)
        self.assertEqual(stats["closeWins"], 2)
        self.assertEqual(stats["closeMedian"], -16.36)
        self.assertEqual(stats["spacExcluded"], 0)

    def test_thirty_days_excludes_spac(self):
        stats = fetch_market.window_stats(D30_ROWS, 30, TODAY)
        self.assertEqual(stats["n"], 11)
        self.assertEqual(stats["wins"], 6)
        self.assertEqual(stats["flat"], 1)
        self.assertEqual(stats["winRate"], 54.5)
        self.assertEqual(stats["medianOpen"], 25.59)
        self.assertEqual(stats["closeN"], 11)
        self.assertEqual(stats["closeWins"], 4)
        self.assertEqual(stats["closeMedian"], -19.84)
        self.assertEqual(stats["spacExcluded"], 1)
        self.assertEqual(stats["days"], 30)

    def test_flat_counted_in_n_not_wins(self):
        rows = [
            row("가나상장", "2026-11-27", 10000, 12000, 20.0, 11000),
            row("보합상장", "2026-11-26", 10000, 10000, 0.0, 9000),
            row("다라상장", "2026-11-25", 10000, 8000, -20.0, 7000),
        ]
        stats = fetch_market.window_stats(rows, 14, TODAY)
        self.assertEqual(stats["n"], 3)
        self.assertEqual(stats["wins"], 1)
        self.assertEqual(stats["flat"], 1)
        self.assertEqual(stats["winRate"], 33.3)


class VerdictTest(unittest.TestCase):
    def d14(self, win_rate, n=5):
        return {"days": 14, "n": n, "wins": round(win_rate * n / 100), "winRate": win_rate,
                "medianOpen": 40.0, "closeN": n, "closeWins": 2}

    def d30(self, win_rate, n=11):
        return {"days": 30, "n": n, "wins": round(win_rate * n / 100), "winRate": win_rate,
                "medianOpen": 25.0, "closeN": n, "closeWins": 4}

    def test_score_pairs(self):
        cases = [
            (60, 9.81, "warm"),
            (40, -3.0, "cold"),
            (50, 0.5, "mid"),
            (60, 0.0, "warm"),      # 상장신호만 +1
            (50, -3.0, "cold"),     # 지수신호만 −1
        ]
        for rate, five, expected in cases:
            with self.subTest(rate=rate, five=five):
                temperature, basis, line, index_ok = fetch_market.verdict(
                    self.d14(rate), self.d30(rate), {"fiveDay": five})
                self.assertEqual(temperature, expected)
                self.assertEqual(basis, "d14")
                self.assertTrue(index_ok)
                self.assertIn(fetch_market.TEMP_LINE[expected], line)

    def test_small_sample_uses_thirty_days(self):
        temperature, basis, line, _ = fetch_market.verdict(
            self.d14(100, n=2), self.d30(54.5), {"fiveDay": 9.81})
        self.assertEqual(basis, "d30")
        self.assertEqual(temperature, "warm")
        self.assertIn("30일", line)

    def test_missing_index(self):
        temperature, basis, line, index_ok = fetch_market.verdict(
            self.d14(60), self.d30(54.5), None)
        self.assertFalse(index_ok)
        self.assertEqual(temperature, "warm")
        self.assertIn("지수", line)

    def test_no_sample_at_all(self):
        empty = {"days": 14, "n": 0, "wins": 0, "winRate": None}
        temperature, basis, line, _ = fetch_market.verdict(
            empty, {**empty, "days": 30}, {"fiveDay": 1.0})
        self.assertEqual(temperature, "mid")
        self.assertEqual(basis, "d30")
        self.assertIn("표본", line)


class MergeListingsTest(unittest.TestCase):
    def test_existing_number_survives_blank_fresh(self):
        previous = [row("엠비디", "2026-11-24", 7000, 5930, -15.29, 4230)]
        fresh = [nw_row("엠비디", "2026-11-24", "7,000", "-", None, "-")]
        merged, new_count = fetch_market.merge_listings(previous, fresh, TODAY)
        self.assertEqual(new_count, 0)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["open"], 5930)
        self.assertEqual(merged[0]["openChange"], -15.29)
        self.assertEqual(merged[0]["close"], 4230)

    def test_blank_previous_filled_by_fresh(self):
        previous = [row("유캐스트", "2026-11-30", 19000, None, None, None)]
        fresh = [nw_row("유캐스트", "2026-11-30", "19,000", "25,000", 31.58, "24,000")]
        merged, new_count = fetch_market.merge_listings(previous, fresh, TODAY)
        self.assertEqual(new_count, 0)
        self.assertEqual(merged[0]["open"], 25000)
        self.assertEqual(merged[0]["openChange"], 31.58)
        self.assertEqual(merged[0]["closeChange"], round((24000 / 19000 - 1) * 100, 2))

    def test_old_rows_dropped_after_forty_five_days(self):
        previous = [
            row("오래된상장", "2026-09-01", 10000, 11000, 10.0, 10500),
            row("최근상장", "2026-11-20", 10000, 11000, 10.0, 10500),
        ]
        merged, _ = fetch_market.merge_listings(previous, [], TODAY)
        self.assertEqual([r["name"] for r in merged], ["최근상장"])

    def test_new_rows_sorted_and_spac_flagged(self):
        fresh = [
            nw_row("신규상장", "2026-11-28", "10,000", "12,000", 20.0, "11,000"),
            nw_row("아이엠스팩9호", "2026-11-27", "2,000", "2,100", 5.0, "1,900"),
            nw_row("미래상장", "2026-12-03", "-", "-", None, "예정"),
        ]
        merged, new_count = fetch_market.merge_listings([], fresh, TODAY)
        self.assertEqual(new_count, 2)                     # 미래 상장은 이력에 넣지 않음
        self.assertEqual([r["name"] for r in merged], ["신규상장", "아이엠스팩9호"])
        self.assertTrue(merged[1]["spac"])
        self.assertFalse(merged[0]["spac"])


class BuildMarketTest(unittest.TestCase):
    def test_stale_keeps_previous_listings(self):
        previous = {
            "asOf": "2026-11-27", "windowDays": 14,
            "stats": {"d14": {"days": 14, "n": 5, "wins": 3, "winRate": 60, "medianOpen": 47.0},
                      "d30": {"days": 30, "n": 11, "wins": 6, "winRate": 54.5, "medianOpen": 25.59}},
            "basis": "d14", "temperature": "warm", "line": fetch_market.TEMP_LINE["warm"],
            "listings": D14_ROWS,
        }
        market = fetch_market.build_market(
            previous, [], dt.datetime(2026, 11, 30, 0, 16, tzinfo=KST), fetch_index=fake_index)
        self.assertTrue(market["stale"])
        self.assertEqual(len(market["listings"]), len(D14_ROWS))
        self.assertEqual(market["asOf"], "2026-11-27")     # 지수를 받아도 기준일 유지
        self.assertEqual(market["temperature"], "warm")
        self.assertEqual(market["stats"]["d14"]["n"], 5)
        self.assertEqual([ix["code"] for ix in market["indices"]], ["KOSDAQ", "KOSPI"])

    def test_full_build_from_fresh_table(self):
        fresh = [
            nw_row("엠비디", "2026-11-24", "7,000", "5,930", -15.29, "4,230"),
            nw_row("하나에어로다이내믹스", "2026-11-20", "5,700", "10,130", 77.72, "6,050"),
            nw_row("에이엘로봇", "2026-11-18", "17,600", "15,100", -14.2, "13,320"),
            nw_row("옵토닉스", "2026-11-17", "12,000", "31,000", 158.33, "18,170"),
            nw_row("영광와이케이엠씨", "2026-11-16", "11,000", "16,170", 47.0, "9,200"),
            nw_row("유캐스트", "2026-11-30", "19,000", "-", None, "상장"),
        ]
        market = fetch_market.build_market(
            {}, fresh, dt.datetime(2026, 11, 30, 0, 16, tzinfo=KST), fetch_index=fake_index)
        self.assertFalse(market["stale"])
        self.assertEqual(market["temperature"], "warm")
        self.assertEqual(market["basis"], "d14")
        self.assertEqual(market["stats"]["d14"]["n"], 5)
        self.assertEqual(market["stats"]["d14"]["medianOpen"], 47.0)
        self.assertEqual(market["asOf"], "2026-11-27")
        self.assertEqual(market["windowDays"], 14)
        self.assertEqual(market["pending"], [{"name": "유캐스트", "date": "2026-11-30"}])
        self.assertTrue(market["indexOk"])
        # 실행마다 바뀌는 값(새 상장 건수)은 파일에 넣지 않는다 — 넣으면 매번 커밋이 생긴다.
        self.assertNotIn("newListings", market)

    def test_index_failure_falls_back_to_saved_history(self):
        previous = {"indices": [{"code": "KOSDAQ", "name": "코스닥", "asOf": "2026-11-27",
                                 "close": 708.99, "dayChange": 8.13, "fiveDay": 9.81,
                                 "history": [{"date": r["date"], "close": r["close"]}
                                             for r in KOSDAQ_ROWS]}]}

        def broken(code):
            raise RuntimeError("blocked")

        market = fetch_market.build_market(
            previous, [nw_row("엠비디", "2026-11-24", "7,000", "5,930", -15.29, "4,230")],
            dt.datetime(2026, 11, 30, 0, 16, tzinfo=KST), fetch_index=broken)
        kosdaq = market["indices"][0]
        self.assertEqual(kosdaq["code"], "KOSDAQ")
        self.assertEqual(kosdaq["fiveDay"], 9.81)
        self.assertEqual(kosdaq["dayChange"], 8.13)
        self.assertTrue(market["indexOk"])


class WriteMarketTest(unittest.TestCase):
    def test_same_content_not_written_twice(self):
        market = fetch_market.build_market(
            {}, [nw_row("엠비디", "2026-11-24", "7,000", "5,930", -15.29, "4,230")],
            dt.datetime(2026, 11, 30, 0, 16, tzinfo=KST), fetch_index=fake_index)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "market.json"
            self.assertTrue(fetch_market.write_market(path, market))
            first = path.read_text(encoding="utf-8")
            self.assertFalse(fetch_market.write_market(path, dict(market)))
            self.assertEqual(path.read_text(encoding="utf-8"), first)
            saved = json.loads(first)
            self.assertEqual(saved["stats"]["d14"]["n"], 1)
            # 값이 실제로 바뀌면 다시 쓴다.
            changed = dict(market, temperature="cold")
            self.assertTrue(fetch_market.write_market(path, changed))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["temperature"], "cold")


if __name__ == "__main__":
    unittest.main()
