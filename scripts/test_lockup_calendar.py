#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""보호예수 해제 캘린더(lockup.json) 단위 테스트 — 네트워크 없이 픽스처로만 돕니다.

픽스처는 2026-12-03 38커뮤니케이션 종목 상세 페이지 원문을 gzip 으로 그대로 저장한 것입니다.
  · 38_enki.html.gz     엔키화이트햇(no=2343) — 표 2개, ~3년·~1개월·예탁일로부터 1년, 확약 세로 표
  · 38_ucast.html.gz    유캐스트(no=2352) — 헤더가 '성명'/'매각제한 기간' 두 줄, 물결표 없음
  · 38_spac.html.gz     신영스팩12호(no=2357) — 4번 표 없음 → none
  · 38_pending.html.gz  피지티(no=2363) — 공모가 확정 전 → pending
"""

import datetime as dt
import gzip
import json
import os
import tempfile
import unittest

from lockup_calendar import (
    add_months,
    build_calendar,
    build_events,
    build_lockup,
    build_stock,
    merge_stocks,
    normalize_period,
    parse_lockup_tables,
    shift_date,
    write_lockup,
)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = dt.date(2026, 12, 3)


def fixture(name: str) -> str:
    path = os.path.join(HERE, "tests", "fixtures", name + ".html.gz")
    with gzip.open(path, "rb") as fp:
        return fp.read().decode("euc-kr")


class PeriodTest(unittest.TestCase):
    def test_years_and_months(self):
        self.assertEqual(normalize_period("~3년")["months"], 36)
        self.assertEqual(normalize_period("3년")["months"], 36)
        self.assertEqual(normalize_period("~1개월")["months"], 1)
        self.assertEqual(normalize_period(" 6 개월 ")["months"], 6)
        self.assertEqual(normalize_period("2년")["months"], 24)
        self.assertEqual(normalize_period("4개월")["months"], 4)

    def test_days(self):
        self.assertEqual(normalize_period("15일")["days"], 15)
        self.assertEqual(normalize_period("~15일")["days"], 15)

    def test_deposit_basis(self):
        spec = normalize_period("예탁일로부터 1년")
        self.assertEqual(spec["months"], 12)
        self.assertEqual(spec["basis"], "deposit")

    def test_none(self):
        self.assertIsNone(normalize_period("-"))
        self.assertIsNone(normalize_period(""))
        self.assertIsNone(normalize_period(None))

    def test_period_keeps_original_label(self):
        self.assertEqual(normalize_period("~3년")["label"], "~3년")


class ShiftDateTest(unittest.TestCase):
    def test_month_end_clamp(self):
        self.assertEqual(add_months(dt.date(2026, 8, 31), 6), dt.date(2027, 2, 28))
        self.assertEqual(add_months(dt.date(2024, 8, 31), 6), dt.date(2025, 2, 28))
        self.assertEqual(add_months(dt.date(2024, 1, 31), 1), dt.date(2024, 2, 29))

    def test_weekend_shifts_to_monday(self):
        day, note = shift_date(dt.date(2026, 12, 11), {"days": 15})
        self.assertEqual(day, dt.date(2026, 12, 28))      # 만기 12/26(토)
        self.assertEqual(note, "영업일 보정")

    def test_weekday_untouched(self):
        day, note = shift_date(dt.date(2026, 12, 11), {"months": 1})
        self.assertEqual(day, dt.date(2027, 1, 11))
        self.assertEqual(note, "")                         # 1/11(월)


class EnkiParseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = fixture("38_enki")
        cls.parsed = parse_lockup_tables(cls.html)

    def test_totals(self):
        p = self.parsed
        self.assertEqual(p["state"], "ok")
        self.assertEqual(p["totalShares"], 10598414)
        self.assertEqual(p["restrictedShares"], 6576527)
        self.assertEqual(p["floatableShares"], 4021887)
        self.assertEqual(p["restrictedRate"], 62.05)
        self.assertEqual(p["floatableRate"], 37.95)

    def test_listing_date_from_page(self):
        self.assertEqual(self.parsed["listingDate"], "2026-12-11")

    def test_holders_sum_matches_total(self):
        total = sum(h["shares"] for h in self.parsed["holders"])
        self.assertEqual(total, self.parsed["restrictedShares"])

    def test_max_shareholder_group(self):
        top = [h for h in self.parsed["holders"] if h["group"] == "최대주주등"]
        self.assertEqual(len(top), 1)
        self.assertEqual(top[0]["shares"], 4124010)       # 38.91%
        self.assertEqual(top[0]["months"], 36)
        self.assertEqual(top[0]["periodLabel"], "~3년")

    def test_venture_1month(self):
        sv = [h for h in self.parsed["holders"]
              if h["name"] == "에스브이" and h["months"] == 1]
        self.assertEqual(len(sv), 1)
        self.assertEqual(sv[0]["shares"], 542225)

    def test_employee_stock_basis_deposit(self):
        emp = [h for h in self.parsed["holders"] if h["group"] == "우리사주조합"]
        self.assertEqual(len(emp), 1)
        self.assertEqual(emp[0]["basis"], "deposit")
        self.assertEqual(emp[0]["shares"], 17000)

    def test_commitments(self):
        got = {c["key"]: c["shares"] for c in self.parsed["commitments"]}
        self.assertEqual(got, {"d15": 12470000, "m1": 273000, "m3": 1589000, "m6": 6610000})
        self.assertEqual(self.parsed["commitRate"], 1.78)
        self.assertEqual(self.parsed["competition"], "933.57:1")

    def test_no_personal_names(self):
        """개인 주주 실명은 남기지 않습니다(주주군 라벨만)."""
        names = " ".join(h.get("name") or "" for h in self.parsed["holders"])
        for person in ("이성권", "조정현", "최창진", "이정민", "정시헌", "장춘배", "서ㅇㅇ"):
            self.assertNotIn(person, names)


class UcastParseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed = parse_lockup_tables(fixture("38_ucast"))

    def test_totals_different_header(self):
        p = self.parsed
        self.assertEqual(p["state"], "ok")
        self.assertEqual(p["totalShares"], 5888910)
        self.assertEqual(p["restrictedShares"], 3721041)
        self.assertEqual(p["floatableRate"], 36.81)

    def test_holders_sum_matches_total(self):
        self.assertEqual(sum(h["shares"] for h in self.parsed["holders"]),
                         self.parsed["restrictedShares"])

    def test_period_without_tilde(self):
        top = [h for h in self.parsed["holders"] if h["group"] == "최대주주등"]
        self.assertEqual(top[0]["months"], 36)             # '3년'

    def test_commitments_inline(self):
        got = {c["key"]: c["shares"] for c in self.parsed["commitments"]}
        self.assertEqual(got.get("m6"), 587000)
        self.assertEqual(got.get("d15"), 10000)


class StatesTest(unittest.TestCase):
    def test_spac_is_none(self):
        parsed = parse_lockup_tables(fixture("38_spac"))
        self.assertEqual(parsed["state"], "none")
        self.assertEqual(parsed["holders"], [])
        stock = build_stock("신영스팩12호", parsed, {}, TODAY, "spac")
        self.assertEqual(stock["events"], [])

    def test_pending_before_price_fixed(self):
        parsed = parse_lockup_tables(fixture("38_pending"))
        self.assertEqual(parsed["state"], "pending")
        self.assertIsNone(parsed["listingDate"])
        self.assertIsNone(parsed["competition"])


class BuildEventsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parsed = parse_lockup_tables(fixture("38_enki"))
        cls.stock = build_stock("엔키화이트햇", parsed, {"listingDate": None}, TODAY, "enki")
        cls.events = cls.stock["events"]

    def test_sorted_and_float_first(self):
        dates = [e["date"] for e in self.events]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(self.events[0]["kind"], "float")
        self.assertEqual(self.events[0]["date"], "2026-12-11")
        self.assertEqual(self.events[0]["shares"], 4021887)

    def test_commit_15days_monday(self):
        ev = [e for e in self.events if e["kind"] == "commit" and e["period"] == "15일"][0]
        self.assertEqual(ev["date"], "2026-12-28")
        self.assertIn("영업일 보정", ev["dateNote"])
        self.assertEqual(ev["basis"], "applied")

    def test_deposit_not_scheduled(self):
        labels = " ".join(e["label"] for e in self.events)
        self.assertNotIn("우리사주", labels)               # 예탁일 기준 → 날짜 계산 안 함

    def test_one_month_events_grouped_by_group(self):
        jan = [e for e in self.events if e["date"] == "2027-01-11" and e["kind"] == "holder"]
        self.assertTrue(jan)
        self.assertEqual({e["label"] for e in jan}, {e["label"] for e in jan})   # 그룹별 한 줄
        self.assertEqual(len(jan), len({e["label"] for e in jan}))

    def test_no_dates_without_listing(self):
        parsed = parse_lockup_tables(fixture("38_enki"))
        stock = build_stock("엔키화이트햇", parsed, {"listingDate": None}, TODAY, "enki")
        stock["listingDate"] = None
        self.assertEqual(build_events(stock), [])

    def test_calendar_has_dday(self):
        cal = build_calendar({"엔키화이트햇": self.stock}, TODAY)
        first = cal[0]
        self.assertEqual(first["name"], "엔키화이트햇")
        self.assertEqual(first["dday"], (dt.date(2026, 12, 11) - TODAY).days)


class MergeStocksTest(unittest.TestCase):
    def test_keeps_old_when_new_is_partial(self):
        old = {"A": {"state": "ok", "listingDate": "2026-12-11",
                     "events": [{"date": "2029-12-11", "kind": "holder"}]}}
        fresh = {"A": {"state": "partial", "listingDate": "2026-12-11", "events": []}}
        merged, changed = merge_stocks(old, fresh, TODAY)
        self.assertEqual(merged["A"]["state"], "ok")
        self.assertEqual(merged["A"]["events"][0]["date"], "2029-12-11")
        self.assertTrue(merged["A"]["stale"])
        self.assertTrue(changed)

    def test_prunes_old_listings(self):
        old = {"OLD": {"state": "ok", "listingDate": "2021-01-05", "events": []},
               "NEW": {"state": "ok", "listingDate": "2026-12-11", "events": []}}
        merged, _ = merge_stocks(old, {}, TODAY)
        self.assertNotIn("OLD", merged)
        self.assertIn("NEW", merged)

    def test_accepts_ok_update(self):
        old = {"A": {"state": "partial", "events": []}}
        fresh = {"A": {"state": "ok", "events": [{"date": "2027-01-11"}]}}
        merged, changed = merge_stocks(old, fresh, TODAY)
        self.assertEqual(merged["A"]["state"], "ok")
        self.assertFalse(merged["A"].get("stale"))
        self.assertTrue(changed)


class WriteLockupTest(unittest.TestCase):
    def test_second_write_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lockup.json")
            payload = {"asOf": "2026-12-03", "stocks": {}}
            self.assertTrue(write_lockup(path, payload))
            self.assertFalse(write_lockup(path, payload))
            with open(path, encoding="utf-8") as fp:
                self.assertEqual(json.load(fp)["asOf"], "2026-12-03")


class ReconcileTest(unittest.TestCase):
    def test_subtotal_reconciliation_csi(self):
        """소액주주 합계 행이 기간별로 반복되는 표 — 소계를 넘지 않게 맞춥니다."""
        parsed = parse_lockup_tables(fixture("38_ucast"))
        self.assertEqual(sum(h["shares"] for h in parsed["holders"]),
                         parsed["restrictedShares"])

    def test_build_lockup_payload(self):
        parsed = parse_lockup_tables(fixture("38_enki"))
        calls = []

        def detail_fn(no):
            calls.append(no)
            return {"market": "코스닥"}, parsed

        items = [{"name": "엔키화이트햇", "no": "2343", "slug": "enki"}]
        payload, changed, _ = build_lockup({}, items, TODAY,
                                           dt.datetime(2026, 12, 3, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=9))),
                                           detail_fn)
        self.assertTrue(changed)
        self.assertEqual(calls, ["2343"])
        self.assertEqual(payload["asOf"], "2026-12-03")
        self.assertEqual(payload["source"]["label"][:2], "38")
        self.assertEqual(payload["stocks"]["엔키화이트햇"]["slug"], "enki")
        self.assertTrue(payload["calendar"])
        self.assertEqual(len(payload["stocks"]["엔키화이트햇"]["events"]),
                         payload["stocks"]["엔키화이트햇"]["eventCount"])

    def test_second_build_unchanged(self):
        parsed = parse_lockup_tables(fixture("38_enki"))
        now = dt.datetime(2026, 12, 3, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        items = [{"name": "엔키화이트햇", "no": "2343", "slug": "enki"}]
        first, _, _ = build_lockup({}, items, TODAY, now, lambda no: ({}, parsed))
        second, changed, _ = build_lockup(json.loads(json.dumps(first)), items, TODAY, now,
                                          lambda no: ({}, parsed))
        self.assertFalse(changed)
        self.assertEqual(first["stocks"], second["stocks"])


if __name__ == "__main__":
    unittest.main()
