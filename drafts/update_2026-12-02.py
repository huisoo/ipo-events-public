#!/usr/bin/env python3
"""2026-12-02(수) 07:30 아침 브리핑 data.json 갱신 (ipo-events-public)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
p = ROOT / "data.json"
d = json.loads(p.read_text(encoding="utf-8"))
ipo = d["ipo"]

DATE = "2026-12-02"
LABEL = "2026년 12월 2일 수요일"
TIME = "07:45"

d["date"] = DATE
d["dateLabel"] = LABEL
d["updatedLabel"] = TIME
d["draftNote"] = f"공모주 {TIME} 기준 · 증권사 혜택 11/21 확인"

ipo["date"] = DATE
ipo["dateLabel"] = LABEL
ipo["updatedAt"] = "2026-12-02T07:45:00+09:00"
ipo["updatedLabel"] = TIME

enki = {
    "name": "엔키화이트햇",
    "market": "코스닥 · 오펜시브 보안",
    "dayBadge": "2일차 · 마감",
    "price": "16,500원",
    "priceNote": "밴드 상단 확정",
    "period": "12/1(화) ~ 12/2(수)",
    "brokers": "신영증권",
    "refund": "12/04(금)",
    "listing": "12/11(금) 예정",
    "minEqual": {
        "shares": "50주",
        "deposit": "412,500원",
        "basis": "신영증권 최소 50주 × 16,500원 × 증거금률 50%",
    },
    "closeDate": "2026-12-02",
    "closeDateLabel": "12/02",
    "closeNote": "",
    "ipoPrice": "16,500원",
    "lockupRate": "1.78%",
    "marketCap": "1,749억",
    "minSubscription": "50주 / 412,500원",
    "fee": "2,000원",
    "equalShares": "21.3만 주",
    "expectedProRata": "",
    "proRata10Shares": "",
    "fullSubscription": "1억 4,025만 원",
    "refundDate": "12/04",
    "listingDate": "12/11",
    "opinion": "균등만 청약 · 비례 패스 (2일차 마감 · 최종 경쟁률은 16시 이후 공개)",
}

woori = {
    "name": "우리투자스팩1호",
    "market": "코스닥 · 스팩(기업인수목적)",
    "dayBadge": "1일차",
    "price": "2,000원",
    "priceNote": "단일가 확정",
    "period": "12/2(수) ~ 12/3(목)",
    "brokers": "우리투자증권",
    "refund": "12/07(월)",
    "listing": "12/14(월) 예정",
    "minEqual": {
        "shares": "100주",
        "deposit": "200,000원",
        "basis": "우리투자증권 최소 100주 × 2,000원 × 증거금률 100%(스팩)",
    },
    "closeDate": "2026-12-03",
    "closeDateLabel": "12/03",
    "closeNote": "",
    "ipoPrice": "2,000원",
    "lockupRate": "0.00%",
    "marketCap": "137억",
    "minSubscription": "100주 / 200,000원",
    "fee": "2,000원",
    "equalShares": "81.3만 주",
    "expectedProRata": "",
    "proRata10Shares": "",
    "fullSubscription": "2억 4,000만 원 (온라인 12만주)",
    "refundDate": "12/07",
    "listingDate": "12/14",
    "opinion": "균등 무난 · 기관 1,150:1, 스팩은 2024년 이후 97%가 시초가 공모가 상회",
}

ipo["subscribe"] = [enki, woori]
ipo["listing"] = {"hasListing": False}

ipo["hanjan"] = {
    "channel": "공모주한잔",
    "channelUrl": "https://www.youtube.com/@공모주한잔",
    "items": [
        {
            "name": "엔키화이트햇",
            "equal": "청약",
            "proportional": "패스",
            "video": {
                "title": "[오늘의 공모주] 엔키화이트햇 (정보보안 테마가 살렸다!)",
                "url": "https://www.youtube.com/watch?v=o5tCGaqzdIw",
                "date": "2026-11-30",
            },
        }
    ],
    "note": "기관 933:1·확약 1.78%는 무난하지만 상장일 유통 664억이 부담 — 비례는 건너뛰고 균등만 짧게 하라고 했어요. 유사 조건 시초 수익확률 72%·평균 +41%지만 최근 수급이 나빠 기대치는 낮춰 잡으라고 합니다.",
    "video": {
        "title": "[오늘의 공모주] 엔키화이트햇 (정보보안 테마가 살렸다!)",
        "url": "https://www.youtube.com/watch?v=o5tCGaqzdIw",
        "date": "2026-11-30",
    },
}

ipo["gongmorin"] = {
    "channel": "공모주투자의법칙(공주)",
    "channelUrl": "https://www.youtube.com/@공모주투자의법칙",
    "note": f"엔키화이트햇 분석·종합점수 영상은 {TIME} 현재까지 미업로드(최신 11/20 하나에어로다이내믹스 상장일) · 12/2 [공모주 경쟁률] 라이브도 미개시",
    "live": {
        "on": True,
        "url": "https://www.youtube.com/@공모주투자의법칙/streams",
    },
}

ipo["next"] = {
    "name": "이노보테라퓨틱스",
    "period": "12/7(월)~12/8(화)",
    "price": "희망 20,000~24,000원",
    "brokers": "한국투자증권",
    "memo": "",
    "closeDate": "2026-12-08",
    "closeDateLabel": "12/08",
    "closeNote": "예정",
    "ipoPrice": "희망 20,000~24,000원",
    "minShares": 20,
    "lockupRate": "",
    "marketCap": "",
    "minSubscription": "",
    "fee": "",
    "equalShares": "",
    "expectedProRata": "",
    "proRata10Shares": "",
    "fullSubscription": "",
    "refundDate": "12/10",
    "listingDate": "",
    "opinion": "",
}

ipo["nextListing"] = {
    "name": "신영스팩12호",
    "period": "12/3(목)",
    "price": "확정 2,000원",
    "brokers": "신영증권",
    "memo": "목요일 상장",
}

p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("written", p)
print("subscribe:", [s["name"] for s in ipo["subscribe"]])
