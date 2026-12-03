"""38 상세 페이지 스펙 보강(parse_spec · enrich_specs) 테스트.

`fetch_ipo_feeds.py --sync-data` 가 오늘 청약·다음 청약·전체 일정·오늘 상장의 **빈** 상세 필드
(확약률·상장일 유통물량·주관사·최소청약주수·확정공모가)만 38 상세 페이지에서 채우고,
이미 채워진 값은 건드리지 않는지 고정 픽스처로 봅니다.

Run with
  python3 -m unittest discover -s tests -p "test_*.py"
"""
import copy
import gzip
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_ipo_feeds as feeds  # noqa: E402


def fixture(name: str) -> str:
    return feeds.decode_kr(gzip.open(ROOT / "tests" / "fixtures" / f"{name}.html.gz", "rb").read())


class ParseSpecTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ucast = fixture("38_ucast")
        cls.pending = fixture("38_pending")
        cls.spac = fixture("38_spac")
        cls.enki = fixture("38_enki")

    def test_listed_stock_specs(self):
        spec = feeds.parse_spec(self.ucast)
        self.assertEqual(spec["ipoPrice"], 19000)                 # 확정공모가
        self.assertEqual(spec["competition"], "173.42:1")
        self.assertEqual(spec["lockupRate"], "0.57%")             # 의무보유확약
        self.assertEqual(spec["brokers"], "유진투자증권 · 신영증권")  # 주간사
        self.assertEqual(spec["totalShares"], 800000)

    def test_pending_stock_has_no_lockup_rate(self):
        """수요예측 전(경쟁률 없음)에는 0.00% 를 확약률로 쓰지 않습니다."""
        spec = feeds.parse_spec(self.pending)
        self.assertEqual(spec["brokers"], "한국투자증권 · 유안타증권")
        self.assertNotIn("lockupRate", spec)
        self.assertNotIn("competition", spec)
        self.assertNotIn("ipoPrice", spec)                        # 확정 전('-')

    def test_spac_zero_lockup_rate_kept(self):
        """경쟁률이 있는 스팩은 확약 0.00% 도 의미 있는 값입니다."""
        spec = feeds.parse_spec(self.spac)
        self.assertEqual(spec["competition"], "1275.80:1")
        self.assertEqual(spec["lockupRate"], "0.00%")

    def test_min_shares_from_broker_row(self):
        html = ("<table><tr><td>일반청약자</td><td>550,000~660,000 주 (25.0~30.0%)</td>"
                "<td>청약증거금율 : 50%</td></tr>"
                "<tr><td>청약 최고한도 : 9,000~11,000 주</td><td>최저 : 10 주</td></tr></table>")
        self.assertEqual(feeds.parse_spec(html)["minShares"], 10)

    def test_min_shares_skipped_when_dash(self):
        html = "<table><tr><td>청약 최고한도 : 9,000 주</td><td>최저 : - 주</td></tr></table>"
        self.assertNotIn("minShares", feeds.parse_spec(html))

    def test_empty_html(self):
        self.assertEqual(feeds.parse_spec(""), {})


class FloatSummaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ucast = fixture("38_ucast")

    def test_matches_known_ucast_values(self):
        from lockup_calendar import parse_lockup_tables
        table = parse_lockup_tables(self.ucast)
        spec = feeds.parse_spec(self.ucast)
        summary = feeds.float_summary(spec, table, "19,000원")
        self.assertEqual(summary, "36.81% (216.8만 주 · 약 412억)")

    def test_without_price_drops_amount(self):
        from lockup_calendar import parse_lockup_tables
        table = parse_lockup_tables(self.ucast)
        self.assertEqual(feeds.float_summary({}, table, ""), "36.81% (216.8만 주)")

    def test_hope_price_not_used_as_amount(self):
        from lockup_calendar import parse_lockup_tables
        table = parse_lockup_tables(self.ucast)
        summary = feeds.float_summary({}, table, "희망 19,000~23,000원")
        self.assertEqual(summary, "36.81% (216.8만 주)")

    def test_no_table(self):
        self.assertEqual(feeds.float_summary({"ipoPrice": 19000}, {}, "19,000원"), "")


class EnrichSpecsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = {"1": fixture("38_ucast"), "2": fixture("38_pending")}
        cls.link = {"유캐스트": "1", "피지티": "2"}

    def data(self):
        return {
            "ipo": {
                "subscribe": [{"name": "유캐스트", "brokers": "", "lockupRate": "", "ipoPrice": ""},
                              {"name": "피지티", "brokers": ""}],
                "next": {"name": "피지티", "lockupRate": "", "minShares": None,
                         "ipoPrice": "희망 18,000~20,000원"},
                "upcoming": {"subscribe": [{"name": "유캐스트", "brokers": ""}],
                             "listing": [{"name": "유캐스트", "brokers": ""}]},
                "listing": {"hasListing": True, "name": "유캐스트", "date": "2026-11-30",
                            "ipoPrice": "19,000원", "lockupRate": "", "floatSummary": "", "brokers": ""},
            }
        }

    def enrich(self, data):
        return feeds.enrich_specs(data, self.link, html_fn=lambda no: self.html.get(no, ""))

    def test_fills_empty_fields(self):
        data = self.data()
        changed, notes = self.enrich(data)
        self.assertTrue(changed)
        ipo = data["ipo"]
        self.assertEqual(ipo["listing"]["lockupRate"], "0.57%")
        self.assertEqual(ipo["listing"]["floatSummary"], "36.81% (216.8만 주 · 약 412억)")
        self.assertEqual(ipo["listing"]["brokers"], "유진투자증권 · 신영증권")
        self.assertEqual(ipo["subscribe"][0]["ipoPrice"], "19,000원")
        self.assertEqual(ipo["subscribe"][0]["lockupRate"], "0.57%")
        self.assertEqual(ipo["upcoming"]["listing"][0]["brokers"], "유진투자증권 · 신영증권")
        self.assertTrue(any("유캐스트" in n for n in notes))

    def test_never_overwrites_existing_values(self):
        data = self.data()
        listing = data["ipo"]["listing"]
        listing.update({"lockupRate": "13.54%", "floatSummary": "88.36% (약 112.3억)",
                        "brokers": "직접 적은 주관사"})
        sub = data["ipo"]["subscribe"][0]
        sub.update({"lockupRate": "1.23%", "brokers": "수동 주관사"})
        self.enrich(data)
        self.assertEqual(listing["lockupRate"], "13.54%")
        self.assertEqual(listing["floatSummary"], "88.36% (약 112.3억)")
        self.assertEqual(listing["brokers"], "직접 적은 주관사")
        self.assertEqual(sub["lockupRate"], "1.23%")
        self.assertEqual(sub["brokers"], "수동 주관사")

    def test_pending_stock_gets_no_lockup_rate(self):
        data = self.data()
        self.enrich(data)
        self.assertFalse(data["ipo"]["next"].get("lockupRate"))          # 0.00% 로 채우지 않음
        self.assertEqual(data["ipo"]["next"]["brokers"], "한국투자증권 · 유안타증권")
        self.assertEqual(data["ipo"]["next"]["ipoPrice"], "희망 18,000~20,000원")   # 희망가 유지

    def test_idempotent(self):
        data = self.data()
        self.assertTrue(self.enrich(data)[0])
        snapshot = copy.deepcopy(data)
        changed, notes = self.enrich(data)
        self.assertFalse(changed)
        self.assertEqual(notes, [])
        self.assertEqual(data, snapshot)

    def test_unknown_name_skipped(self):
        data = self.data()
        data["ipo"]["subscribe"].append({"name": "모르는종목", "brokers": ""})
        changed, _ = self.enrich(data)
        self.assertFalse(data["ipo"]["subscribe"][-1]["brokers"])
        self.assertTrue(changed)                       # 나머지는 채워짐

    def test_no_upcoming_dict(self):
        data = {"ipo": {"listing": {"hasListing": False, "body": "다음은 12/07"}}}
        self.assertEqual(self.enrich(data), (False, []))


class MainWiringTest(unittest.TestCase):
    def test_no_enrich_flag_registered(self):
        """main() 이 --no-enrich 를 받아들이는지(파서 수준 확인)."""
        import inspect
        src = inspect.getsource(feeds.main)
        self.assertIn("--no-enrich", src)
        self.assertIn("enrich_specs(data, link_nos)", src)


if __name__ == "__main__":
    unittest.main()
