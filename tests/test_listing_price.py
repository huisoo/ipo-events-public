"""상장 당일 시초가·종가 반영(fetch_listing_price.py) 테스트.

GitHub Actions(평일 KST 09:07 open · 15:40 close)에서
· 오늘 상장 종목이 없거나 이미 값이 채워져 있으면 오류 없이 exit 0 으로 끝나고,
· 값이 실제로 바뀔 때만 data.json·points·배너를 건드리는지 봅니다.

Run with
  python3 -m unittest discover -s tests -p "test_*.py"
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_listing_price as flp  # noqa: E402

TODAY = flp.dt.datetime.now(flp.KST).date()
YESTERDAY = (TODAY - flp.dt.timedelta(days=1)).isoformat()

QUOTE = {"cd": "0231Y0", "nm": "신영스팩12호", "sv": 2000, "nv": 1872,
         "ov": 2400, "hv": 2705, "lv": 1871, "ms": "CLOSE"}
YESTERDAY_QUOTE = {"cd": "0231Y0", "nm": "신영스팩12호", "sv": 2000, "nv": 2400,
                   "ov": 2400, "hv": 2705, "lv": 1871, "ms": "CLOSE"}


def listing(**over):
    base = {
        "hasListing": True,
        "name": "신영스팩12호",
        "date": TODAY.isoformat(),
        "code": "0231Y0",
        "ipoPrice": "2,000원",
        "openPrice": "",
        "openChange": "",
        "closePrice": "",
        "closeChange": "",
        "lockupRate": "13.54%",
        "floatSummary": "88.36% (약 112.3억)",
        "points": ["물량·확약: 첫날 유통 88.36%", "주의할 점: 6개월 확약 외 전량 유통"],
    }
    base.update(over)
    return base


class ListingPriceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "data.json"
        self.write(ipo={"date": TODAY.isoformat(), "listing": listing()})
        self.banner_calls = []
        self.pages_calls = []

    def tearDown(self):
        self.tmp.cleanup()

    # ---------------------------------------------------------------- 도움말
    def write(self, ipo):
        self.path.write_text(json.dumps({"date": TODAY.isoformat(), "ipo": ipo},
                                        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def run_cli(self, *args, quote=None):
        argv = ["fetch_listing_price.py", *args, "--data", str(self.path)]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(flp, "fetch_realtime", lambda code, **kw: dict(quote or QUOTE)), \
                mock.patch.object(flp, "regenerate_banner", lambda: self.banner_calls.append(1) or True), \
                mock.patch.object(flp, "regenerate_pages", lambda: self.pages_calls.append(1) or True), \
                redirect_stdout(out), redirect_stderr(err):
            code = flp.main()
        return code, out.getvalue(), err.getvalue()

    # ---------------------------------------------------------------- close
    def test_close_applies_price_and_points(self):
        code, out, _ = self.run_cli("--mode", "close", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        item = self.read()["ipo"]["listing"]
        self.assertEqual(item["closePrice"], "1,872원")
        self.assertEqual(item["closeChange"], "-6.40%")
        self.assertEqual(item["points"][0],
                         "종가 1,872원(-6.40%) · 시초 2,400원(+20%) 대비 -22.00%")
        # 다른 필드는 그대로
        self.assertEqual(item["lockupRate"], "13.54%")
        self.assertEqual(item["floatSummary"], "88.36% (약 112.3억)")
        self.assertEqual(item["points"][1], "물량·확약: 첫날 유통 88.36%")
        self.assertIn("적용", out)

    def test_close_second_run_is_noop(self):
        self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--stamp", "15:40")
        first = self.path.read_text(encoding="utf-8")
        code, out, _ = self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--stamp", "15:41")
        self.assertEqual(code, 0)
        self.assertEqual(self.path.read_text(encoding="utf-8"), first)   # 파일 그대로
        self.assertIn("이미 반영", out)
        self.assertEqual(self.read()["ipo"]["listing"]["points"][0].count("종가"), 1)

    def test_close_replaces_existing_sisecho_line(self):
        self.write(ipo={"date": TODAY.isoformat(), "listing": listing(
            points=["시초 2,400원(+20%) · 장 초반 흐름", "물량·확약: 88.36%"])})
        code, _, _ = self.run_cli("--mode", "close", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        points = self.read()["ipo"]["listing"]["points"]
        self.assertEqual(len(points), 2)                       # 줄이 늘지 않음
        self.assertTrue(points[0].startswith("종가 "))
        self.assertEqual(points[1], "물량·확약: 88.36%")

    def test_close_without_open_price(self):
        quote = dict(QUOTE)
        quote["ov"] = None
        code, _, _ = self.run_cli("--mode", "close", "--apply-data", "--if-needed", quote=quote)
        self.assertEqual(code, 0)
        self.assertEqual(self.read()["ipo"]["listing"]["points"][0], "종가 1,872원(-6.40%)")

    def test_banner_and_pages_only_when_changed(self):
        self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--banner", "--pages")
        self.assertEqual(len(self.banner_calls), 1)
        self.assertEqual(len(self.pages_calls), 1)
        self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--banner", "--pages")
        self.assertEqual(len(self.banner_calls), 1)            # 두 번째는 그대로
        self.assertEqual(len(self.pages_calls), 1)

    # ---------------------------------------------------------------- open
    def test_open_mode_sets_open_and_early(self):
        code, _, _ = self.run_cli("--mode", "open", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        item = self.read()["ipo"]["listing"]
        self.assertEqual(item["openPrice"], "2,400원")
        self.assertEqual(item["openChange"], "+20%")
        self.assertEqual(item["earlyPrice"], "1,872원")
        self.assertEqual(item["earlyChange"], "-6.40%")
        self.assertNotIn("closePrice", [k for k, v in item.items() if v])
        self.assertEqual(item["points"][0], "물량·확약: 첫날 유통 88.36%")   # points 는 안 건드림

    # ---------------------------------------------------------------- skip
    def test_no_listing_skips_with_if_needed(self):
        self.write(ipo={"date": TODAY.isoformat(),
                        "listing": {"hasListing": False, "body": "다음은 12/07 이노보테라퓨틱스"}})
        before = self.path.read_text(encoding="utf-8")
        code, out, _ = self.run_cli("--mode", "open", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        self.assertIn("오늘 상장 종목이 없습니다", out)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        # 지플래그가 없으면 같은 상황이 오류
        code, _, err = self.run_cli("--mode", "open", "--apply-data")
        self.assertEqual(code, 1)
        self.assertIn("오늘 상장 종목이 없습니다", err)

    def test_stale_listing_card_skips(self):
        self.write(ipo={"date": YESTERDAY, "listing": listing(date=YESTERDAY)})
        before = self.path.read_text(encoding="utf-8")
        code, out, _ = self.run_cli("--mode", "close", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        self.assertIn("오늘 상장 카드가 아닙니다", out)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_empty_market_data_skips(self):
        quote = dict(QUOTE)
        quote["ov"] = None
        quote["nv"] = None
        code, out, _ = self.run_cli("--mode", "open", "--apply-data", "--if-needed", quote=quote)
        self.assertEqual(code, 0)
        self.assertIn("값이 비어 있습니다", out)

    def test_code_mismatch_skips(self):
        self.write(ipo={"date": TODAY.isoformat(), "listing": listing(code="000000")})
        before = self.path.read_text(encoding="utf-8")
        code, out, _ = self.run_cli("0231Y0", "--mode", "close", "--apply-data", "--if-needed")
        self.assertEqual(code, 0)
        self.assertIn("다릅니다", out)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_stamp_not_applied_when_unchanged(self):
        self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--stamp", "15:40")
        label = self.read()["updatedLabel"]
        self.run_cli("--mode", "close", "--apply-data", "--if-needed", "--stamp", "16:05")
        self.assertEqual(self.read()["updatedLabel"], label)


class HelperTest(unittest.TestCase):
    def test_pct_between(self):
        self.assertEqual(flp.pct_between("1,872원", "2,400원"), "-22.00%")
        self.assertEqual(flp.pct_between("", "2,400원"), "")

    def test_close_point_without_change(self):
        self.assertEqual(flp.close_point({"close": "1,872원"}), "종가 1,872원")

    def test_update_points_prepends(self):
        item = {"points": ["가", "나", "다"]}
        self.assertTrue(flp.update_points(item, "종가 1,000원"))
        self.assertEqual(item["points"][0], "종가 1,000원")
        self.assertEqual(len(item["points"]), 4)
        self.assertFalse(flp.update_points(item, "종가 1,000원"))     # 같은 줄이면 변화 없음


class FallbackTest(unittest.TestCase):
    """실시간 폴링이 막힌 환경(또는 일시 장에)에서도 종가 모드는 동작해야 합니다."""

    def test_fetch_realtime_falls_back_to_mobile(self):
        def fake(url, timeout=20, headers=None):
            if "polling" in url:
                raise OSError("blocked")
            return {"closePrice": "1,872", "stockName": "신영스팩12호", "marketStatus": "CLOSE"}

        with mock.patch.object(flp, "_json_from_url", fake), \
                mock.patch.object(flp.time, "sleep", lambda *_: None):
            item = flp.fetch_realtime("0231Y0")
        self.assertEqual(item["nv"], 1872)
        self.assertIsNone(item.get("ov"))
        self.assertIn("basic", item["source"])

    def test_fetch_realtime_raises_when_both_fail(self):
        def fake(url, **kw):
            raise OSError("blocked")
        with mock.patch.object(flp, "_json_from_url", fake), \
                mock.patch.object(flp.time, "sleep", lambda *_: None):
            with self.assertRaises(RuntimeError):
                flp.fetch_realtime("0231Y0")

    def test_main_skips_when_quote_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text(json.dumps({"date": TODAY.isoformat(),
                                        "ipo": {"listing": listing()}}, ensure_ascii=False),
                            encoding="utf-8")
            before = path.read_text(encoding="utf-8")

            def boom(code, **kw):
                raise RuntimeError("네이버 실시간 시세 요청 실패")

            for extra, want in ((["--if-needed"], 0), ([], 1)):
                argv = ["x", "--mode", "close", "--apply-data", *extra, "--data", str(path)]
                with mock.patch.object(sys, "argv", argv), \
                        mock.patch.object(flp, "fetch_realtime", boom), \
                        redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(flp.main(), want)
            self.assertEqual(path.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
