"""오늘 카드(ipo.subscribe · ipo.listing) 자동 갱신 테스트.

GitHub Actions(평일 06:13·16:13)가 38커뮤니케이션 표만으로 오늘 날짜·오늘 청약·오늘 상장을
채우면서, 07:30 루틴이 채운 정밀 필드(minEqual·opinion·시초가·points)를 지우지 않는지 봅니다.

Run with
  python3 -m unittest                       (저장소 루트 — tests/ 전체)
  python3 -m unittest discover -s tests -p "test_*.py"
"""
import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_ipo_feeds as feeds  # noqa: E402

KST = feeds.KST
TODAY = dt.date(2026, 12, 3)
NOW = dt.datetime(2026, 12, 3, 6, 13, 0, tzinfo=KST)


def schedule_row(name, period, fixed="", band="", brokers="한국투자증권"):
    return {"name": name, "period": period, "price_fixed": fixed,
            "price_band": band, "competition": "", "brokers": brokers}


SCHEDULE = [
    schedule_row("우리투자스팩1호", "2026.12.02~12.03", fixed="2,000", brokers="우리투자증권"),
    schedule_row("신영스팩12호", "2026.11.26~11.27", fixed="2,000", brokers="신영증권"),
    schedule_row("이노보테라퓨틱스", "2026.12.07~12.08", band="20,000~24,000"),
    schedule_row("다비오", "2026.12.09~12.10", band="12,300~16,600", brokers="대신증권"),
]

NEW_LISTINGS = [
    {"name": "신영스팩12호", "date": "2026-12-03", "ipoPrice": "2,000",
     "open": "-", "openChange": "%", "close": "상장"},
    {"name": "엔키화이트햇", "date": "2026-12-11", "ipoPrice": "16,500",
     "open": "-", "openChange": "%", "close": "예정"},
    {"name": "하나에어로다이내믹스", "date": "2026-11-20", "ipoPrice": "5,700",
     "open": "10,130", "openChange": "77.72%", "close": "6,050"},
]


def base_data():
    """07:30 루틴이 오늘(12/3) 카드를 채워 둔 상태."""
    return {
        "date": "2026-12-02",
        "dateLabel": "2026년 12월 2일 수요일",
        "updatedAt": "2026-12-02T16:05:00+09:00",
        "updatedLabel": "16:05",
        "draftNote": "공모주 16:05 기준 · 증권사 혜택 11/21 확인",
        "benefitsAsOf": "2026-11-21",
        "ipo": {
            "date": "2026-12-03",
            "dateLabel": "2026년 12월 3일 목요일",
            "updatedAt": "2026-12-03T07:36:00+09:00",
            "updatedLabel": "07:36",
            "subscribe": [{
                "name": "우리투자스팩1호",
                "market": "코스닥 · 스팩(기업인수목적)",
                "dayBadge": "2일차 · 마감",
                "price": "2,000원",
                "priceNote": "단일가 확정",
                "period": "12/2(수) ~ 12/3(목)",
                "brokers": "우리투자증권",
                "refund": "12/07(월)",
                "listing": "12/14(월) 예정",
                "minEqual": {"shares": "100주", "deposit": "200,000원",
                             "basis": "우리투자증권 최소 100주 × 2,000원 × 증거금률 100%(스팩)"},
                "closeDate": "2026-12-03",
                "closeDateLabel": "12/03",
                "closeNote": "",
                "ipoPrice": "2,000원",
                "lockupRate": "0.00%",
                "marketCap": "137억",
                "minSubscription": "100주 / 200,000원",
                "minShares": 100,
                "refundDate": "12/07",
                "listingDate": "12/14",
                "opinion": "균등 무난 · 오늘 16시 마감",
            }],
            "cancelled": [],
            "listing": {
                "hasListing": True, "name": "신영스팩12호", "date": "2026-12-03",
                "brokers": "신영증권", "ipoPrice": "2,000원",
                "openPrice": "2,400원", "openChange": "+20%",
                "closePrice": "", "closeChange": "",
                "lockupRate": "13.54%", "floatSummary": "88.36% (약 112.3억)",
                "priceBand": "1,200원 ~ 8,000원 (60~400%)",
                "shareSummary": "스팩 단독 상장 · 상장 첫날 VI 미적용",
                "points": ["물량·확약: 첫날 유통 88.36%"],
            },
            "hanjan": {"channelUrl": "https://www.youtube.com/@공모주한잔",
                       "items": [{"name": "우리투자스팩1호", "equal": "청약"}],
                       "note": "우리투자스팩1호 분석 영상 미업로드"},
            "gongmorin": {"channelUrl": "https://www.youtube.com/@공모주투자의법칙",
                          "verdict": "관망", "score": "C+",
                          "note": "우리투자스팩1호 종합점수 C+", "live": {"on": True}},
            "next": {"name": "이노보테라퓨틱스", "period": "12/7(월)~12/8(화)",
                     "price": "희망 20,000~24,000원", "brokers": "한국투자증권",
                     "minShares": 20},
            "upcoming": {"subscribe": [], "listing": []},
        },
    }


def run_sync(data, schedule=None, new_listings=None, details=None, now=NOW):
    """네트워크 없이 sync_ipo_data 를 돌린다(상세 페이지는 주입한 details 로 대체)."""
    details = details or {}
    return feeds.sync_ipo_data(
        data, schedule if schedule is not None else SCHEDULE,
        new_listings if new_listings is not None else NEW_LISTINGS,
        {name: name for name in details}, now.date(), now=now,
        fetch_detail_fn=lambda no: details.get(no, {}))


class CellFormatTest(unittest.TestCase):
    def test_won_cell(self):
        self.assertEqual(feeds.won_cell("16,500"), "16,500원")
        self.assertEqual(feeds.won_cell("2,000"), "2,000원")
        for empty in ("-", "", "상장", "예정", None):
            self.assertEqual(feeds.won_cell(empty), "")

    def test_pct_cell(self):
        self.assertEqual(feeds.pct_cell("77.72%"), "+77.7%")
        self.assertEqual(feeds.pct_cell("-20%"), "-20.0%")
        self.assertEqual(feeds.pct_cell("%"), "")

    def test_change_against(self):
        self.assertEqual(feeds.change_against("6,050원", "5,700원"), "+6.1%")
        self.assertEqual(feeds.change_against("13,690원", "19,000원"), "-27.9%")
        self.assertEqual(feeds.change_against("", "5,700원"), "")


class BuildTodaySubscribeTest(unittest.TestCase):
    def test_only_items_in_period(self):
        items = feeds.build_today_subscribe(SCHEDULE, TODAY)
        self.assertEqual([it["name"] for it in items], ["우리투자스팩1호"])

    def test_period_price_and_badges(self):
        item = feeds.build_today_subscribe(SCHEDULE, TODAY)[0]
        self.assertEqual(item["period"], "12/2(수) ~ 12/3(목)")
        self.assertEqual(item["closeDate"], "2026-12-03")
        self.assertEqual(item["closeDateLabel"], "12/03")
        self.assertEqual(item["price"], "2,000원")
        self.assertEqual(item["ipoPrice"], "2,000원")
        self.assertEqual(item["dayBadge"], "2일차 · 마감")
        self.assertEqual(item["brokers"], "우리투자증권")

    def test_first_day_badge_and_hope_price(self):
        day1 = dt.date(2026, 12, 2)
        item = [it for it in feeds.build_today_subscribe(SCHEDULE, day1)
                if it["name"] == "우리투자스팩1호"][0]
        self.assertEqual(item["dayBadge"], "1일차")
        hope = feeds.build_today_subscribe(SCHEDULE, dt.date(2026, 12, 7))[0]
        self.assertEqual(hope["price"], "희망 20,000~24,000원")
        self.assertEqual(hope["priceNote"], "공모가 미확정")

    def test_single_day_badge(self):
        rows = [schedule_row("원데이", "2026.12.04~12.04", fixed="5,000")]
        self.assertEqual(feeds.build_today_subscribe(rows, dt.date(2026, 12, 4))[0]["dayBadge"],
                         "오늘 마감")


class MergeTodaySubscribeTest(unittest.TestCase):
    def test_same_day_keeps_manual_fields(self):
        data = base_data()
        old = data["ipo"]["subscribe"][0]
        changed, _ = run_sync(data)
        item = data["ipo"]["subscribe"][0]
        for key in ("minEqual", "minShares", "lockupRate", "marketCap",
                    "minSubscription", "opinion", "priceNote", "listing"):
            self.assertEqual(item.get(key), old.get(key), key)
        self.assertTrue(changed)

    def test_ended_item_removed(self):
        data = base_data()
        data["ipo"]["subscribe"].append({
            "name": "엔키화이트햇", "period": "12/1(화) ~ 12/2(수)",
            "closeDate": "2026-12-02", "opinion": "균등만 청약"})
        run_sync(data)
        names = [it["name"] for it in data["ipo"]["subscribe"]]
        self.assertNotIn("엔키화이트햇", names)
        self.assertIn("우리투자스팩1호", names)

    def test_missing_from_feed_but_still_open_kept(self):
        data = base_data()
        data["ipo"]["subscribe"].append({
            "name": "표에서빠진종목", "period": "12/2(수) ~ 12/4(금)",
            "closeDate": "2026-12-04", "opinion": "유지"})
        run_sync(data)
        kept = [it for it in data["ipo"]["subscribe"] if it["name"] == "표에서빠진종목"]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["opinion"], "유지")

    def test_new_day_drops_yesterday_opinion(self):
        data = base_data()
        data["ipo"]["date"] = "2026-12-02"          # 어제 카드
        data["ipo"]["subscribe"][0]["opinion"] = "어제 결론"
        run_sync(data)
        item = data["ipo"]["subscribe"][0]
        self.assertNotIn("opinion", item)
        # 금액·확약처럼 종목 자체의 값은 그대로 남는다
        self.assertEqual(item["minEqual"]["deposit"], "200,000원")
        self.assertEqual(item["lockupRate"], "0.00%")

    def test_hope_to_fixed_price_replaces_amounts(self):
        data = base_data()
        data["ipo"]["date"] = "2026-12-02"
        data["ipo"]["subscribe"][0]["price"] = "희망 1,800~2,200원"
        data["ipo"]["subscribe"][0]["ipoPrice"] = "희망 1,800~2,200원"
        row = schedule_row("우리투자스팩1호", "2026.12.02~12.03", fixed="2,000",
                           brokers="우리투자증권")
        data["ipo"]["subscribe"][0]["priceNote"] = "희망가"
        changed, notes = run_sync(data, schedule=[row], new_listings=[])
        item = data["ipo"]["subscribe"][0]
        self.assertEqual(item["price"], "2,000원")
        self.assertEqual(item["ipoPrice"], "2,000원")
        self.assertNotIn("minEqual", item)
        self.assertNotIn("marketCap", item)
        self.assertTrue(any("공모가 확정" in n for n in notes))

    def test_cancelled_name_not_added(self):
        data = base_data()
        data["ipo"]["cancelled"] = [{"name": "우리투자스팩1호", "reason": "철회"}]
        run_sync(data)
        self.assertEqual(data["ipo"]["subscribe"], [])


class BuildTodayListingTest(unittest.TestCase):
    def test_today_listing(self):
        item = feeds.build_today_listing(NEW_LISTINGS, TODAY)
        self.assertEqual(item["name"], "신영스팩12호")
        self.assertTrue(item["hasListing"])
        self.assertEqual(item["ipoPrice"], "2,000원")
        self.assertEqual(item["openPrice"], "")        # 아직 시초가 전
        self.assertEqual(item["closePrice"], "")

    def test_prices_become_strings(self):
        item = feeds.build_today_listing(NEW_LISTINGS, dt.date(2026, 11, 20))
        self.assertEqual(item["openPrice"], "10,130원")
        self.assertEqual(item["openChange"], "+77.7%")
        self.assertEqual(item["closePrice"], "6,050원")
        self.assertEqual(item["closeChange"], "+6.1%")

    def test_no_listing_today(self):
        self.assertIsNone(feeds.build_today_listing(NEW_LISTINGS, dt.date(2026, 12, 4)))
        self.assertIsNone(feeds.build_today_listing(None, TODAY))


class MergeTodayListingTest(unittest.TestCase):
    def test_same_stock_keeps_points_and_fetched_prices(self):
        old = base_data()["ipo"]["listing"]
        new = feeds.build_today_listing(NEW_LISTINGS, TODAY)
        item = feeds.merge_today_listing(old, new, same_day=True)
        self.assertEqual(item["points"], old["points"])
        self.assertEqual(item["openPrice"], "2,400원")     # 09:05 보강 값 유지
        self.assertEqual(item["lockupRate"], "13.54%")

    def test_new_stock_drops_previous_details(self):
        old = base_data()["ipo"]["listing"]
        new = feeds.build_today_listing(NEW_LISTINGS, dt.date(2026, 11, 20))
        item = feeds.merge_today_listing(old, new, same_day=False)
        self.assertEqual(item["name"], "하나에어로다이내믹스")
        self.assertNotIn("points", item)
        self.assertNotIn("lockupRate", item)

    def test_no_listing_gives_next_hint(self):
        item = feeds.merge_today_listing({"hasListing": True, "name": "x"},
                                        None, same_day=False,
                                        hint="다음은 12/11(금) 엔키화이트햇")
        self.assertEqual(item, {"hasListing": False, "body": "다음은 12/11(금) 엔키화이트햇"})


class SyncTodayCardsTest(unittest.TestCase):
    def test_date_fields_use_run_time(self):
        data = base_data()
        run_sync(data)
        self.assertEqual(data["date"], "2026-12-03")
        self.assertEqual(data["dateLabel"], "2026년 12월 3일 목요일")
        self.assertEqual(data["updatedAt"], "2026-12-03T06:13:00+09:00")
        self.assertEqual(data["updatedLabel"], "06:13")
        self.assertEqual(data["ipo"]["date"], "2026-12-03")
        self.assertEqual(data["ipo"]["updatedLabel"], "06:13")
        # 혜택 확인 기준은 건드리지 않고, draftNote 의 시각만 바꾼다
        self.assertEqual(data["benefitsAsOf"], "2026-11-21")
        self.assertEqual(data["draftNote"], "공모주 06:13 기준 · 증권사 혜택 11/21 확인")

    def test_listing_when_none_keeps_previous_card(self):
        data = base_data()
        before = copy.deepcopy(data["ipo"]["listing"])
        run_sync(data, new_listings=None)
        self.assertEqual(data["ipo"]["listing"], before)

    def test_no_listing_today_sets_hint(self):
        data = base_data()
        data["ipo"]["listing"] = {"hasListing": True, "name": "엔키화이트햇",
                                  "date": "2026-12-02", "points": ["어제"]}
        only_future = [r for r in NEW_LISTINGS if r["name"] != "신영스팩12호"]
        run_sync(data, new_listings=only_future)
        listing = data["ipo"]["listing"]
        self.assertFalse(listing["hasListing"])
        self.assertIn("엔키화이트햇", listing["body"])
        self.assertNotIn("points", listing)

    def test_day_rollover_clears_stale_channel_notes(self):
        data = base_data()
        data["ipo"]["date"] = "2026-12-02"
        data["ipo"]["hanjan"]["items"].append({"name": "엔키화이트햇", "equal": "패스"})
        run_sync(data)
        hanjan = data["ipo"]["hanjan"]
        self.assertEqual([it["name"] for it in hanjan["items"]], ["우리투자스팩1호"])
        gm = data["ipo"]["gongmorin"]
        self.assertEqual(gm.get("note", ""), "")
        self.assertEqual(gm.get("verdict", ""), "")
        self.assertFalse(gm["live"]["on"])

    def test_same_day_keeps_channel_notes(self):
        data = base_data()
        run_sync(data)
        self.assertEqual(data["ipo"]["gongmorin"]["verdict"], "관망")
        self.assertTrue(data["ipo"]["gongmorin"]["live"]["on"])

    def test_idempotent_on_second_run(self):
        data = base_data()
        run_sync(data)

        def snap():
            return {k: v for k, v in data["ipo"].items()
                    if k not in ("updatedAt", "updatedLabel")}

        first = json.dumps(snap(), sort_keys=True, ensure_ascii=False)
        later = dt.datetime(2026, 12, 3, 16, 13, 0, tzinfo=KST)
        run_sync(data, now=later)
        self.assertEqual(json.dumps(snap(), sort_keys=True, ensure_ascii=False), first)


class SyncIpoDataTest(unittest.TestCase):
    def test_upcoming_and_next_still_synced(self):
        data = base_data()
        run_sync(data)
        names = [it["name"] for it in data["ipo"]["upcoming"]["subscribe"]]
        self.assertIn("이노보테라퓨틱스", names)
        self.assertEqual(data["ipo"]["next"]["name"], "이노보테라퓨틱스")
        self.assertEqual(data["ipo"]["nextListing"]["name"], "엔키화이트햇")

    def test_details_fill_market_and_refund(self):
        data = base_data()
        details = {"이노보테라퓨틱스": {"market": "코스닥", "code": "123456",
                                      "refund": "2026-12-10"}}
        run_sync(data, details=details)
        item = [it for it in data["ipo"]["upcoming"]["subscribe"]
                if it["name"] == "이노보테라퓨틱스"][0]
        self.assertEqual(item["market"], "코스닥")
        self.assertEqual(item["code"], "123456")
        self.assertEqual(item["refund"], "2026-12-10")

    def test_closed_schedule_rows_removed_from_upcoming(self):
        data = base_data()
        closed = schedule_row("지난종목", "2026.11.30~12.01", fixed="5,000")
        run_sync(data, schedule=SCHEDULE + [closed])
        names = [it["name"] for it in data["ipo"]["upcoming"]["subscribe"]]
        self.assertNotIn("지난종목", names)

    def test_listing_code_and_brokers_filled(self):
        """상장 카드에 종목코드·주관사를 넣어 두면 09:05 시초가 보강이 코드 없이 돈다."""
        data = base_data()
        data["ipo"]["listing"] = {"hasListing": False}
        details = {"신영스팩12호": {"market": "코스닥", "code": "442770"}}
        run_sync(data, details=details)
        listing = data["ipo"]["listing"]
        self.assertEqual(listing["code"], "442770")
        self.assertEqual(listing["market"], "코스닥")
        self.assertEqual(listing["brokers"], "신영증권")


if __name__ == "__main__":
    unittest.main()
