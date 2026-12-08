#!/usr/bin/env python3
"""종목별 공모주 SEO 페이지(ipo/{slug}/index.html)와 sitemap.xml 생성기.

data.json 의 현재·예정 청약/상장 종목마다 정적 HTML 한 장을 만들고, 만든 모든 페이지를
sitemap.xml 에 넣습니다. 빌드 도구 없이 저장소에 그대로 커밋되는 정적 파일입니다.

원칙
  · 확인된 값만 표시합니다 — data.json 에 없는 값은 줄 자체를 뺍니다(추정 금지).
    최소 증거금만 기존 화면과 같은 규칙(공모가 × 최소주수 × 일반 50%·스팩 100%)으로
    계산하고, 희망가·미확인 주수는 '약'·'10주 추정'으로 표시합니다.
  · 이미 만든 과거 종목 폴더는 지우지 않습니다 — 검색 유입 404 를 막습니다.
  · 같은 data.json 이면 결과 HTML 이 바이트 단위로 같습니다(불필요한 커밋 방지).
  · 가족 보드·개인 정보는 넣지 않습니다. 공개된 청약 일정과 공개 채널 요약만 씁니다.

실행
  python3 scripts/generate_ipo_pages.py             # 저장소 루트의 data.json → ipo/, sitemap.xml
  python3 scripts/generate_ipo_pages.py --dry-run   # 무엇이 바뀔지만 출력
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from html import escape
from urllib.parse import quote

SITE = "https://ipo.mydon.kr"
SITE_NAME = "마이돈"
BANNER = SITE + "/banner.png"
# 공식 출처 링크 — DART 공시통합검색(회사명을 채우고 바로 검색까지 실행)과 38커뮤니케이션 공모주 일정
DART_SEARCH = "https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm="
DART_SEARCH_TAIL = "&autoSearch=Y"
SOURCE_38 = "https://www.38.co.kr/html/fund/index.htm?o=k"
GA_ID = "G-HEM23030KG"
ADSENSE_CLIENT = "ca-pub-4762132472898728"

DEPOSIT_RATE = 0.5        # 일반 공모주(리츠 포함) — 청약증거금 50%
DEPOSIT_RATE_SPAC = 1.0   # 스팩(기업인수목적회사) — 청약증거금 100%
DEFAULT_MIN_SHARES = 10
_WEEKDAYS = "월화수목금토일"


# ────────────────────────────────────────────── 이름 → slug
# 국어의 로마자 표기법(간이) 표. URL 은 ASCII 로 두어 sitemap·canonical·공유 어디서나
# 인코딩 문제가 없게 하고, 이름이 바뀌어도 새 slug 로 새 페이지를 만들어 옛 URL 을 지킵니다.
_CHO = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_JUNG = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe",
         "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
_JONG = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "p", "l", "l", "p",
         "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]


def romanize_ko(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:          # 완성형 한글 음절
            s = code - 0xAC00
            out.append(_CHO[s // 588] + _JUNG[(s % 588) // 28] + _JONG[s % 28])
        else:
            out.append(ch)
    return "".join(out)


def slugify(name: str) -> str:
    """'엔키화이트햇' → 'enkihwaiteuhaet', '범한메카텍(구.두산메카텍)' → 'beomhanmekatek-gu-dusanmekatek'."""
    raw = romanize_ko(str(name or ""))
    kept = []
    for ch in raw.lower():
        kept.append(ch if (ch.isascii() and ch.isalnum()) else "-")
    slug = re.sub(r"-+", "-", "".join(kept)).strip("-")
    return slug[:80].strip("-") or "stock"


# ────────────────────────────────────────────── 날짜·금액
def parse_day(value, ref: dt.date | None = None) -> dt.date | None:
    """'2026-12-04' · '2026.12.4' · '12/04' · '12/04(금)' → date. 연도가 없으면 ref 로 채웁니다."""
    s = str(value or "").strip()
    m = re.match(r"^(\d{4})[-./](\d{1,2})[-./](\d{1,2})", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[/.](\d{1,2})", s)
    if m and ref:
        try:
            day = dt.date(ref.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
        # 12월에 적힌 '1/5' 처럼 연말을 넘어가는 표기 보정
        if (ref - day).days > 180:
            day = dt.date(ref.year + 1, day.month, day.day)
        return day
    return None


def parse_period(text, ref: dt.date | None = None) -> tuple[dt.date | None, dt.date | None]:
    """'12/1(화) ~ 12/2(수)' · '12/7(월)~12/8(화)' → (시작, 끝)."""
    s = str(text or "")
    parts = [p for p in re.split(r"~|∼|–|—", s) if p.strip()]
    if len(parts) < 2:
        return None, None
    return parse_day(parts[0], ref), parse_day(parts[1], ref)


def fmt_md(day: dt.date | None, ref: dt.date | None) -> str:
    """'12/2(수)' — 해가 다르면 '2027.1.21(목)'."""
    if not day:
        return ""
    label = f"{day.month}/{day.day}({_WEEKDAYS[day.weekday()]})"
    if ref and day.year != ref.year:
        label = f"{day.year}.{day.month}.{day.day}({_WEEKDAYS[day.weekday()]})"
    return label


def fmt_full(day: dt.date) -> str:
    return f"{day.year}년 {day.month}월 {day.day}일({_WEEKDAYS[day.weekday()]})"


def fmt_won(value: int) -> str:
    return f"{value:,}원"


def offer_price(price) -> dict | None:
    """'확정 16,500원' · '희망 20,000~24,000원' → {'value': 상단, 'estimated': bool, 'range': bool}
    (app.js 의 offerPrice 와 같은 규칙 — 범위면 보수적으로 상단을 씁니다.)"""
    s = re.sub(r"\s+", "", str(price or ""))
    if not s:
        return None
    values = []
    for chunk in re.findall(r"\d[\d,]*", s):
        try:
            n = int(chunk.replace(",", ""))
        except ValueError:
            continue
        if n > 0:
            values.append(n)
    if not values:
        return None
    return {"value": max(values),
            "estimated": not re.search("확정", s) or "희망" in s,
            "range": len(values) > 1}


def is_spac(name: str) -> bool:
    # data.json 의 spac 플래그는 리츠도 포함하므로 증거금률은 이름으로만 판별합니다(app.js 와 동일).
    return bool(re.search(r"스팩|기업인수목적", str(name or "")))


def normalize(value) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def unknown(value) -> bool:
    """app.js shareUnknown 과 같은 '미확인' 판정 — 이런 값은 화면에서 뺍니다."""
    s = str(value or "").strip()
    if not s:
        return True
    return bool(re.match(r"^미정", s) or re.match(r"^확인\s*(필요|못|전)", s)
                or re.match(r"^(-+|tbd|n/a)$", s, re.I))


# ────────────────────────────────────────────── data.json → 종목 레코드
def _fill(rec: dict, values: dict, source: str) -> None:
    for key, value in values.items():
        if value in (None, "", [], {}):
            continue
        if rec.get(key) in (None, "", [], {}):
            rec[key] = value
    if source not in rec["sources"]:
        rec["sources"].append(source)


def build_records(data: dict, ref: dt.date | None = None,
                  lockup: dict | None = None) -> tuple[list[dict], dt.date, dict]:
    """data.json → (종목 레코드 목록, 기준일, ipo 블록).

    여러 목록에 같은 종목이 나오면 먼저 나온(더 자세한) 값을 남기고 빈 칸만 채웁니다.
    lockup 은 lockup.json 의 stocks — 이름이 같은 종목에 보호예수 해제 일정을 붙입니다.
    """
    ipo = (data or {}).get("ipo") or {}
    ref_day = ref or parse_day(ipo.get("date")) or dt.date.today()
    records: dict[str, dict] = {}
    order: list[str] = []

    def merge(name, values, source):
        name = str(name or "").strip()
        if not name:
            return
        if name not in records:
            records[name] = {"name": name, "sources": []}
            order.append(name)
        _fill(records[name], values, source)

    # ① 오늘 청약 중인 종목 — 화면과 같은 자세한 값
    for it in ipo.get("subscribe") or []:
        if not isinstance(it, dict):
            continue
        start, end = parse_period(it.get("period"), ref_day)
        close = parse_day(it.get("closeDate"), ref_day)
        if end is None:
            end = close
        merge(it.get("name"), {
            "market": it.get("market"),
            "day_badge": it.get("dayBadge"),
            "price": it.get("price"),
            "price_note": it.get("priceNote"),
            "period_label": it.get("period"),
            "start": start,
            "end": end,
            "brokers": it.get("brokers"),
            "refund": parse_day(it.get("refundDate"), ref_day) or parse_day(it.get("refund"), ref_day),
            "refund_label": it.get("refund"),
            "listing": parse_day(it.get("listingDate"), ref_day) or parse_day(it.get("listing"), ref_day),
            "listing_label": it.get("listing"),
            "min_equal": it.get("minEqual") if isinstance(it.get("minEqual"), dict) else None,
            "min_subscription": it.get("minSubscription"),
            "market_cap": it.get("marketCap"),
            "lockup": it.get("lockupRate"),
            "fee": it.get("fee"),
            "equal_shares": it.get("equalShares"),
            "full_subscription": it.get("fullSubscription"),
            "competition": it.get("competition") or it.get("competitionRate") or it.get("institutionRate"),
            "opinion": it.get("opinion"),
        }, "subscribe")

    # ② 다음 청약 종목(오늘 요약 하단 카드)
    nxt = ipo.get("next")
    if isinstance(nxt, dict):
        start, end = parse_period(nxt.get("period"), ref_day)
        if end is None:
            end = parse_day(nxt.get("closeDate"), ref_day)
        merge(nxt.get("name"), {
            "price": nxt.get("ipoPrice") or nxt.get("price"),
            "period_label": nxt.get("period"),
            "start": start,
            "end": end,
            "brokers": nxt.get("brokers"),
            "refund": parse_day(nxt.get("refundDate"), ref_day),
            "listing": parse_day(nxt.get("listingDate"), ref_day),
            "min_shares": nxt.get("minShares"),
            "min_subscription": nxt.get("minSubscription"),
            "market_cap": nxt.get("marketCap"),
            "lockup": nxt.get("lockupRate"),
            "fee": nxt.get("fee"),
            "equal_shares": nxt.get("equalShares"),
            "full_subscription": nxt.get("fullSubscription"),
            "opinion": nxt.get("opinion"),
            "memo": nxt.get("memo"),
        }, "next")

    upcoming = ipo.get("upcoming") if isinstance(ipo.get("upcoming"), dict) else {}
    # ③ 38커뮤니케이션 기준 전체 일정 — 확인된 최소 주수·환불일이 여기에 있습니다
    for it in upcoming.get("subscribe") or []:
        if not isinstance(it, dict):
            continue
        merge(it.get("name"), {
            "market": it.get("market"),
            "price": it.get("price"),
            "start": parse_day(it.get("start"), ref_day),
            "end": parse_day(it.get("end"), ref_day),
            "brokers": it.get("brokers"),
            "refund": parse_day(it.get("refund"), ref_day),
            "min_shares": it.get("minShares"),
            "spac": bool(it.get("spac")) or None,
        }, "upcoming.subscribe")

    # ④ 오늘 상장 종목
    listing_today = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
    if listing_today.get("hasListing"):
        merge(listing_today.get("name"), {
            "market": listing_today.get("market"),
            "listing": parse_day(listing_today.get("date"), ref_day),
            "price": listing_today.get("ipoPrice"),
            "lockup": listing_today.get("lockupRate"),
            "open_price": listing_today.get("openPrice"),
            "open_change": listing_today.get("openChange"),
            "close_price": listing_today.get("closePrice") or listing_today.get("earlyPrice"),
            "close_change": listing_today.get("closeChange") or listing_today.get("earlyChange"),
            "float_summary": listing_today.get("floatSummary"),
        }, "listing")

    # ⑤ 다음 상장 종목
    nxt_listing = ipo.get("nextListing")
    if isinstance(nxt_listing, dict):
        merge(nxt_listing.get("name"), {
            "listing": parse_day(nxt_listing.get("period"), ref_day),
            "price": nxt_listing.get("price"),
            "brokers": nxt_listing.get("brokers"),
            "listing_label": nxt_listing.get("period"),
            "memo": nxt_listing.get("memo"),
        }, "nextListing")

    # ⑥ 상장 예정 목록
    for it in upcoming.get("listing") or []:
        if not isinstance(it, dict):
            continue
        merge(it.get("name"), {
            "market": it.get("market"),
            "listing": parse_day(it.get("date"), ref_day),
            "price": it.get("price"),
            "brokers": it.get("brokers"),
        }, "upcoming.listing")

    # ⑦ 청약 철회 — 검색으로 들어오는 사람에게 '철회'를 알려 주는 편이 낫습니다
    for it in ipo.get("cancelled") or []:
        if not isinstance(it, dict):
            continue
        merge(it.get("name"), {
            "cancelled": parse_day(it.get("cancelledDate"), ref_day),
            "cancel_reason": it.get("reason"),
        }, "cancelled")

    out = []
    stocks = (lockup or {}).get("stocks") or {}
    for name in order:
        rec = enrich(records[name], ref_day)
        if rec:
            if stocks.get(name):
                rec["lockup_calendar"] = stocks[name]
            out.append(rec)
    return out, ref_day, ipo


def deposit_of(rec: dict) -> dict | None:
    """최소 청약 증거금 — 확인된 값(minEqual)이 있으면 그대로, 없으면 기존 화면과 같은 규칙으로 계산.

    청약 일정도 최소 주수도 없는 상장-only 종목은 계산하지 않습니다(근거 없는 금액을 만들지 않기 위해).
    """
    if not (rec.get("start") and rec.get("end")) and not rec.get("min_shares") and not rec.get("min_equal"):
        return None
    min_equal = rec.get("min_equal") or {}
    amount = None
    if not unknown(min_equal.get("deposit")):
        parsed = offer_price(min_equal.get("deposit"))
        if parsed:
            amount = parsed["value"]
        if amount:
            shares = min_equal.get("shares") or ""
            return {
                "amount": amount,
                "label": fmt_won(amount),
                "shares_label": str(shares),
                "shares_estimated": False,
                "price_estimated": False,
                "spac": bool(re.search(r"100\s*%", str(min_equal.get("basis") or ""))) or is_spac(rec["name"]),
                "basis": str(min_equal.get("basis") or ""),
                "confirmed": True,
            }
    price = offer_price(rec.get("price"))
    if not price:
        return None
    raw = rec.get("min_shares")
    try:
        shares = int(raw)
    except (TypeError, ValueError):
        shares = 0
    estimated_shares = shares <= 0
    if estimated_shares:
        shares = DEFAULT_MIN_SHARES
    spac = is_spac(rec["name"])
    rate = DEPOSIT_RATE_SPAC if spac else DEPOSIT_RATE
    amount = int(round(price["value"] * shares * rate))
    basis = ("{price} · {shares} · 증거금 {rate}%{spac} 기준".format(
        price=("희망가 상단" if price["range"] else ("희망가" if price["estimated"] else "확정가")),
        shares=("최소 청약 주수 미확인 · {0}주 기준 추정".format(shares) if estimated_shares
                else "증권신고서 최소 {0}주".format(shares)),
        rate=int(rate * 100),
        spac="(스팩)" if spac else ""))
    return {
        "amount": amount,
        "label": ("약 " if price["estimated"] else "") + fmt_won(amount),
        "shares_label": ("10주 추정" if estimated_shares else f"{shares}주"),
        "shares_estimated": estimated_shares,
        "price_estimated": price["estimated"],
        "spac": spac,
        "basis": basis,
        "confirmed": False,
    }


def status_of(rec: dict, ref: dt.date) -> dict:
    """배지 — 청약 예정 / 청약 진행 중 / 청약 마감 / 상장 예정 / 상장 완료 / 청약 철회."""
    if rec.get("cancelled"):
        return {"key": "cancel", "label": "청약 철회",
                "sub": f"{fmt_md(rec['cancelled'], ref)} 철회"}
    start, end, listing = rec.get("start"), rec.get("end"), rec.get("listing")
    if start and end:
        if ref < start:
            return {"key": "soon", "label": "청약 예정", "sub": f"D-{(start - ref).days}"}
        if start <= ref <= end:
            total = (end - start).days + 1
            day_no = (ref - start).days + 1
            sub = str(rec.get("day_badge") or "").strip() or f"{day_no}일차"
            if end == ref and "마감" not in sub:
                sub = f"{sub} · 오늘 마감" if total > 1 else "오늘 마감"
            return {"key": "live", "label": "청약 진행 중", "sub": sub}
        if listing and ref > listing:
            return {"key": "listed", "label": "상장 완료", "sub": f"{fmt_md(listing, ref)} 상장"}
        if listing and ref == listing:
            return {"key": "listed", "label": "오늘 상장", "sub": ""}
        return {"key": "closed", "label": "청약 마감", "sub": f"{fmt_md(end, ref)} 마감"}
    if listing:
        if ref < listing:
            return {"key": "soon", "label": "상장 예정", "sub": f"D-{(listing - ref).days}"}
        if ref == listing:
            return {"key": "listed", "label": "오늘 상장", "sub": ""}
        return {"key": "listed", "label": "상장 완료", "sub": f"{fmt_md(listing, ref)} 상장"}
    return {"key": "soon", "label": "일정 확인 중", "sub": ""}


def enrich(rec: dict, ref: dt.date) -> dict | None:
    """레코드에 표시용 파생 값(slug·배지·기간 라벨·증거금)을 채웁니다."""
    if not rec.get("name"):
        return None
    start, end = rec.get("start"), rec.get("end")
    period_label = str(rec.get("period_label") or "").strip()
    if not period_label and start and end:
        period_label = (f"{fmt_md(start, ref)} ~ {fmt_md(end, ref)}" if start != end
                        else fmt_md(start, ref))
    rec["period_label"] = period_label

    market = str(rec.get("market") or "").strip()
    rec["market"] = market
    rec["sector"] = ""
    if "·" in market:
        head, _, tail = market.partition("·")
        rec["market"], rec["sector"] = head.strip(), tail.strip()
    elif " " in market:
        head, _, tail = market.partition(" ")
        rec["market"], rec["sector"] = head.strip(), tail.strip()

    if start and end:
        rec["period_label"] = (f"{fmt_md(start, ref)} ~ {fmt_md(end, ref)}" if start != end
                               else fmt_md(start, ref))
    else:
        rec["period_label"] = period_label

    # 날짜가 있는 값은 우리 표기로 다시 씁니다(12/04(금) → 12/4(금) 처럼 목록마다 다른 표기를 맞춤).
    # 청약 마감일보다 앞선 환불일은 원본 데이터가 어긋난 값이라 화면에서 뺍니다.
    refund = rec.get("refund")
    if start and end and refund and not (refund > max(start, end)):
        refund = None
        rec["refund"] = None
    rec["refund_label"] = fmt_md(refund, ref) if refund else ""
    listing = rec.get("listing")
    rec["listing_label"] = fmt_md(listing, ref) if listing else ""
    if listing and listing > ref and rec["listing_label"]:
        rec["listing_label"] = f"{rec['listing_label']} 예정"

    rec["status"] = status_of(rec, ref)
    rec["deposit"] = deposit_of(rec)
    rec["slug"] = slugify(rec["name"])
    rec["url"] = f"{SITE}/ipo/{rec['slug']}/"
    rec["price"] = str(rec.get("price") or "").strip()
    rec["price_note"] = str(rec.get("price_note") or "").strip()
    rec["is_active"] = rec["status"]["key"] in ("live", "soon", "closed")
    return rec


# ────────────────────────────────────────────── 문구
def build_title(rec: dict) -> str:
    if rec.get("cancelled"):
        return f"{rec['name']} 공모주 청약 철회 | {SITE_NAME}"
    if not (rec.get("start") or rec.get("period_label")):
        return f"{rec['name']} 상장일·공모가 | {SITE_NAME}"
    return f"{rec['name']} 공모주 청약 일정·최소 증거금·환불일 | {SITE_NAME}"


def build_description(rec: dict) -> str:
    name = rec["name"]
    if rec["status"]["key"] == "cancel":
        when = fmt_full(rec["cancelled"]) if rec.get("cancelled") else ""
        reason = str(rec.get("cancel_reason") or "").strip()
        return (f"{name} 공모주 청약이 " + (f"{when} " if when else "") + "철회되었습니다."
                + (f" 사유: {reason}." if reason else "") + " 일정과 철회 내용을 정리했습니다.")[:300]
    parts: list[str] = []
    if rec.get("period_label"):
        parts.append(f"청약 {rec['period_label']}")
    if rec.get("brokers"):
        parts.append(f"주관사 {rec['brokers']}")
    if rec.get("price"):
        price = rec["price"]
        if rec.get("price_note") and "확정" not in price and "희망" not in price:
            price = f"{price} ({rec['price_note']})"
        parts.append(f"공모가 {price}")
    dep = rec.get("deposit")
    if dep:
        chip = f" ({dep['shares_label']})" if dep["shares_label"] else ""
        parts.append(f"최소 증거금 {dep['label']}{chip}")
    if rec.get("refund") and rec["status"]["key"] != "cancel":
        parts.append(f"환불일 {rec['refund_label']}")
    if rec.get("listing"):
        parts.append(f"상장일 {rec['listing_label']}")
    if rec["status"]["key"].startswith("cancel"):
        parts.append("청약 철회")
    lk = rec.get("lockup_calendar") or {}
    if lk.get("state") == "ok" and lk.get("restrictedShares") and lk.get("totalShares"):
        parts.append(f"상장 후 보호예수 {lk.get('restrictedRate')}% 묶임(해제 일정)")
    if not parts:
        return f"{name} 공모주 청약·상장 일정을 마이돈에서 정리했습니다."
    head = f"{name} 공모주" if rec.get("start") else f"{name}"
    if rec["status"]["key"] == "cancel":
        tail = ". 청약 철회 사유와 일정을 정리했습니다."
    elif rec.get("deposit"):
        tail = ". 균등 최소 증거금과 일정을 한 화면에 정리했습니다."
    else:
        tail = ". 청약·상장 일정을 한 화면에 정리했습니다."
    return (head + " — " + " · ".join(parts) + tail)[:300]


def faq_pairs(rec: dict, ref: dt.date) -> list[tuple[str, str]]:
    """확인된 값으로만 만드는 Q&A — 없는 값은 질문 자체를 뺍니다."""
    name = rec["name"]
    out: list[tuple[str, str]] = []
    if rec["status"]["key"] == "cancel":
        reason = str(rec.get("cancel_reason") or "").strip()
        when = fmt_full(rec["cancelled"]) if rec.get("cancelled") else ""
        out.append((f"{name} 공모주 청약은 어떻게 되었나요?",
                    (f"{when} 청약이 철회되었습니다." if when else "청약이 철회되었습니다.")
                    + (f" 사유는 {reason}" if reason else "")))
        return out
    if rec.get("start") and rec.get("end"):
        period = (f"{fmt_full(rec['start'])}부터 {fmt_full(rec['end'])}까지"
                  if rec["start"] != rec["end"] else fmt_full(rec["start"]))
        out.append((f"{name} 공모주 청약 일정은?",
                    f"{period} 청약합니다." + (f" 주관사는 {rec['brokers']}입니다." if rec.get("brokers") else "")))
    if rec.get("price"):
        note = f" ({rec['price_note']})" if rec.get("price_note") else ""
        out.append((f"{name} 공모가는?",
                    ("확정 공모가는 " if "확정" in rec["price"] else "공모가는 ") + rec["price"] + note + "입니다."))
    dep = rec.get("deposit")
    if dep:
        basis = f" {dep['basis']}." if dep.get("basis") else ""
        out.append((f"{name} 최소 청약 증거금은?",
                    f"최소 증거금은 {dep['label']}입니다.{basis}"))
    if rec.get("refund") and rec["status"]["key"] != "cancel":
        out.append((f"{name} 청약 증거금 환불일은?", f"{fmt_full(rec['refund'])}에 환불됩니다."))
    if rec.get("listing"):
        when = fmt_full(rec["listing"])
        if rec["status"]["key"] == "listed" and rec["listing"] <= ref:
            out.append((f"{name} 상장일은?", f"{when} 상장했습니다."))
        else:
            out.append((f"{name} 상장일은?", f"{when} 상장 예정입니다."))
    elif rec["status"]["key"] != "cancel":
        out.append((f"{name} 상장일은?",
                    "아직 공시되지 않았습니다. 확정되면 이 페이지에 반영합니다."))
    lk = rec.get("lockup_calendar") or {}
    if lk.get("state") == "ok" and lk.get("restrictedShares"):
        events = [e for e in (lk.get("events") or []) if e.get("kind") != "float"]
        if events:
            first = events[0]
            day = parse_day(first.get("date"))
            if day:
                out.append((f"{name} 보호예수 해제일은?",
                            f"가장 가까운 해제는 {fmt_full(day)} {first['label']} "
                            f"{int(first['shares']):,}주입니다. "
                            "공시된 매각제한기간을 상장일에 더해 계산했고, 실제 반환일은 달라질 수 있습니다."))
        floatable = lk.get("floatableShares")
        if floatable:
            rate = lk.get("floatableRate")
            out.append((f"{name} 상장 후 유통가능 물량은?",
                        f"공모후 {int(lk['totalShares']):,}주 중 {int(lk['restrictedShares']):,}주"
                        f"({lk.get('restrictedRate')}%)가 보호예수로 묶여 있고, 상장일 유통가능 물량은 "
                        f"{int(floatable):,}주" + (f"({rate}%)" if rate else "") + "입니다."))
    return out


# ────────────────────────────────────────────── CSS / HTML 조각
CSS = """
:root{--bg:#f4f6f8;--card:#fff;--sunken:#f7f8f9;--bg2:#f2f4f6;--line:#e5e8eb;--line2:#d1d6db;
--ink:#191f28;--ink2:#4e5968;--ink3:#8b95a1;--blue:#3182f6;--blue-deep:#1b64da;--blue-soft:#e8f3ff;
--green:#02a262;--green-soft:#e7f6ef;--red:#f04452;--red-soft:#fdecee;--r:16px}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;color-scheme:light}
body{margin:0;background:var(--bg);color:var(--ink);font-size:15px;line-height:1.5;letter-spacing:-.012em;
word-break:keep-all;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;
font-family:"Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR","Malgun Gothic",system-ui,sans-serif}
body,button{font-variant-numeric:tabular-nums}
.wrap{max-width:min(100%,460px);margin:0 auto;padding:14px 16px calc(28px + env(safe-area-inset-bottom))}
a{color:var(--blue);text-underline-offset:2px}
.sr-only{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:2px 2px 10px}
.brand{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:700;letter-spacing:-.02em;color:var(--ink2);text-decoration:none}
.brand svg{width:18px;height:18px;flex:none;color:var(--blue);display:block}
.top-date{font-size:11px;color:var(--ink3)}
.bc{font-size:11px;color:var(--ink3);margin:0 2px 6px;display:flex;gap:5px;flex-wrap:wrap}
.bc a{color:var(--ink3);text-decoration:none}
.bc a:hover{text-decoration:underline}
h1{margin:2px 0 0;font-size:22px;font-weight:700;letter-spacing:-.04em;line-height:1.25;color:var(--ink)}
h1 .h1-sub{display:block;font-size:13px;font-weight:500;letter-spacing:-.01em;color:var(--ink3);margin-top:4px}
.badges{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:9px 0 0}
.badge{font-size:11px;font-weight:700;letter-spacing:-.01em;border-radius:6px;padding:2px 7px;background:var(--bg2);color:var(--ink2)}
.badge.is-live{background:var(--blue-soft);color:var(--blue-deep)}
.badge.is-soon{background:var(--blue-soft);color:var(--blue-deep)}
.badge.is-closed{background:var(--bg2);color:var(--ink2)}
.badge.is-listed{background:var(--green-soft);color:var(--green)}
.badge.is-cancel{background:var(--red-soft);color:var(--red)}
.badge.is-soft{background:var(--bg2);color:var(--ink2)}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:14px;margin:10px 0 0;box-shadow:0 1px 2px rgba(25,31,40,.04)}
.lead{display:flex;align-items:baseline;gap:7px;flex-wrap:wrap}
.lead b{font-size:26px;font-weight:700;letter-spacing:-.04em;line-height:1.1}
.lead span{font-size:11.5px;font-weight:500;color:var(--ink3)}
.lead-sub{margin:5px 0 0;font-size:12px;font-weight:500;color:var(--ink2)}
.dep{margin:11px 0 0;padding:11px 13px;background:var(--blue-soft);border-radius:10px}
.dep-k{font-size:11px;font-weight:600;color:var(--blue-deep);letter-spacing:-.01em}
.dep-v{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap;margin-top:1px}
.dep-v b{font-size:20px;font-weight:700;letter-spacing:-.03em;line-height:1.2;color:var(--ink)}
.dep-v em{font-style:normal;font-size:11px;font-weight:600;color:var(--ink2);background:#fff;border-radius:5px;padding:1px 6px}
.dep-b{margin:5px 0 0;font-size:10.5px;line-height:1.5;color:var(--ink2)}
h2.sh{margin:18px 2px 0;font-size:13px;font-weight:700;letter-spacing:-.02em;color:var(--ink)}
.dl{margin:8px 0 0;padding:2px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--r)}
.row{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:9px 0;border-top:1px solid var(--line);font-size:13px}
.row:first-child{border-top:0}
.row dt{flex:none;color:var(--ink2);font-weight:500}
.row dd{margin:0;text-align:right;font-weight:600;color:var(--ink);line-height:1.45}
.row dd small{display:block;font-size:10.5px;font-weight:500;color:var(--ink3);margin-top:1px}
.row dd.is-strong{font-size:14px;font-weight:700;letter-spacing:-.02em}
.cta{display:flex;align-items:center;justify-content:center;gap:6px;min-height:48px;margin:14px 0 0;
border-radius:12px;background:var(--blue);color:#fff;text-decoration:none;font-size:14px;font-weight:700;letter-spacing:-.02em}
.cta:active{background:var(--blue-deep)}
.cta.is-ghost{background:var(--card);color:var(--ink);border:1px solid var(--line2);font-weight:600}
.others{margin:8px 0 0;padding:2px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--r)}
.others a{display:flex;align-items:baseline;justify-content:space-between;gap:10px;padding:10px 0;border-top:1px solid var(--line);
font-size:13px;font-weight:600;color:var(--ink);text-decoration:none}
.others a:first-child{border-top:0}
.others a .o-when{flex:none;font-size:11px;font-weight:500;color:var(--ink3)}
.others a .o-b{display:flex;gap:6px;align-items:baseline;flex-wrap:wrap}
.others a .o-mk{font-size:10px;font-weight:600;color:var(--ink3);background:var(--bg2);border-radius:4px;padding:0 4px}
.ins{margin:8px 0 0;padding:2px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--r)}
.ins-i{padding:11px 0;border-top:1px solid var(--line)}
.ins-i:first-child{border-top:0}
.ins-top{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:10.5px;color:var(--ink3)}
.ins-top .v{font-size:9.5px;font-weight:700;border-radius:4px;padding:0 5px;background:var(--blue-soft);color:var(--blue-deep)}
.ins-top .v.is-post{background:var(--green-soft);color:var(--green)}
.ins-t{margin:4px 0 0;font-size:13px;font-weight:600;line-height:1.4}
.ins-t a{color:var(--ink);text-decoration:none}
.ins-t a:hover{text-decoration:underline}
.ins ul{margin:5px 0 0;padding:0 0 0 13px;display:grid;gap:3px}
.ins li{font-size:11.5px;line-height:1.5;color:var(--ink2)}
.faq{margin:8px 0 0;padding:4px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--r)}
.faq-i{padding:11px 0;border-top:1px solid var(--line)}
.faq-i:first-child{border-top:0}
.faq-q{margin:0;font-size:13px;font-weight:700;letter-spacing:-.02em;color:var(--ink)}
.faq-a{margin:4px 0 0;font-size:12.5px;line-height:1.6;color:var(--ink2)}
.cmt{margin:8px 0 0;padding:13px 14px;background:var(--card);border:1px solid var(--line);border-radius:var(--r);font-size:13px;line-height:1.6;color:var(--ink2)}
.note{margin:16px 2px 0;font-size:11px;line-height:1.65;color:var(--ink3)}
.note b{font-weight:600;color:var(--ink2)}
.src{margin:6px 2px 0;font-size:10.5px;color:var(--ink3)}
.off{margin:8px 4px 0;font-size:11.5px;line-height:1.7;color:var(--ink2)}
.off a{color:var(--ink);text-decoration:underline;text-underline-offset:2px;text-decoration-color:var(--line2)}
/* 상장 후 보호예수(의무보유) 해제 일정 — 일정은 경고가 아니라 중립 색으로 */
.lkc{margin:8px 0 0;padding:13px 14px 12px;background:var(--card);border:1px solid var(--line);border-radius:var(--r)}
.lk-sum{margin:0;font-size:12.5px;line-height:1.55;color:var(--ink2)}
.lk-sum b{font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums}
.lk{list-style:none;margin:11px 0 0;padding:0;border-top:1px solid var(--line)}
.lk-e{display:grid;grid-template-columns:62px minmax(0,1fr) auto;align-items:baseline;column-gap:8px;
  padding:8px 0 7px;border-bottom:1px solid var(--line)}
.lk-e-d{font-size:11.5px;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums;white-space:nowrap}
.lk-e-l{font-size:12px;line-height:1.45;color:var(--ink2);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lk-e-t{display:inline-block;margin-left:4px;font-size:9.5px;font-weight:600;border-radius:4px;
  padding:0 4px;vertical-align:1px;background:var(--bg2);color:var(--ink3);white-space:nowrap}
.lk-e-t.is-commit{border:1px dashed var(--line2);background:transparent}
.lk-e-t.is-float{background:var(--blue-soft);color:var(--blue-deep)}
.lk-e-q{font-size:11.5px;font-weight:600;color:var(--ink2);text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.lk-e-q i{font-style:normal;display:block;font-size:10.5px;font-weight:500;color:var(--ink3)}
.lk-e-n{grid-column:2 / span 2;margin-top:1px;font-size:10px;line-height:1.4;color:var(--ink3)}
.lk-e.is-float .lk-e-d,.lk-e.is-float .lk-e-q{color:var(--blue-deep)}
/* 확약은 '신청 수량'이라 배정 물량과 섞이지 않게 숫자를 한 단계 흐리게 */
.lk-e.is-commit .lk-e-q{color:var(--ink3);font-weight:600}
.lk-e.is-commit .lk-e-d{color:var(--ink2)}
.lk-f{margin:10px 0 0;font-size:10.5px;line-height:1.55;color:var(--ink3)}
.lk-f b{font-weight:600;color:var(--ink2)}
.foot{margin:18px 0 0;padding-top:12px;border-top:1px solid var(--line);display:flex;justify-content:space-between;align-items:baseline;gap:6px 12px;flex-wrap:wrap;font-size:10.5px;color:var(--ink3)}
.foot a{color:var(--ink3)}
.foot-nav{display:flex;flex-wrap:wrap;align-items:center;gap:2px 0}
.foot-nav a{font-weight:600;color:var(--ink2);text-decoration:none;white-space:nowrap}
.foot-nav a+a::before{content:"·";margin:0 7px;color:var(--ink3);font-weight:400}
@media (min-width:520px){body{font-size:15px}}
""".strip()


def e(value) -> str:
    return escape(str(value or ""), quote=True)


def _row(label: str, value: str, sub: str = "", strong: bool = False) -> str:
    if not value:
        return ""
    cls = " class=\"is-strong\"" if strong else ""
    small = f"<small>{sub}</small>" if sub else ""
    return f"<div class=\"row\"><dt>{label}</dt><dd{cls}>{value}{small}</dd></div>"


def _dl(rows: list[str]) -> str:
    rows = [r for r in rows if r]
    if not rows:
        return ""
    return "<dl class=\"dl\">" + "".join(rows) + "</dl>"


def official_source_html(rec: dict) -> str:
    """청약 정보 표 아래에 붙는 공식 출처 링크 한 줄 — DART 공시와 38 일정."""
    name = rec["name"]
    dart = DART_SEARCH + quote(name) + DART_SEARCH_TAIL
    links = (
        f'<a href="{e(dart)}" target="_blank" rel="nofollow noopener">'
        f'금융감독원 전자공시(DART)에서 「{e(name)}」 공시 검색</a>'
        " · "
        f'<a href="{e(SOURCE_38)}" target="_blank" rel="nofollow noopener">'
        "38커뮤니케이션 공모주 일정</a>"
    )
    return f'<p class="off">공식 출처: {links}</p>'


def matching_insights(insights: dict, name: str) -> list[dict]:
    """insights.json 에서 제목에 종목명이 들어간 최근 영상·블로그 글(최대 2건)."""
    keys = {normalize(name)}
    base = re.split(r"[(\[]", str(name))[0].strip()
    if base:
        keys.add(normalize(base))
    keys = {k for k in keys if len(k) >= 2}
    blogs = {item.get("id"): item for item in (insights.get("blogs") or []) if isinstance(item, dict)}
    hits: list[dict] = []

    def hit(title: str) -> bool:
        t = normalize(title).lower()
        return any(k.lower() in t for k in keys)

    for vid, item in (insights.get("videos") or {}).items():
        if not isinstance(item, dict) or not hit(item.get("title")):
            continue
        hits.append({
            "kind": "영상",
            "kind_class": "",
            "source": item.get("channelTitle") or "유튜브",
            "published": str(item.get("published") or "")[:10],
            "title": item.get("title") or "",
            "url": f"https://www.youtube.com/watch?v={vid}",
            "summary": [s for s in (item.get("summary") or []) if str(s).strip()][:2],
        })
    for pid, item in (insights.get("posts") or {}).items():
        if not isinstance(item, dict) or not hit(item.get("title")):
            continue
        blog = blogs.get(item.get("blogId")) or {}
        hits.append({
            "kind": "블로그",
            "kind_class": " is-post",
            "source": item.get("source") or blog.get("name") or "네이버 블로그",
            "published": str(item.get("published") or "")[:10],
            "title": item.get("title") or "",
            "url": item.get("url") or f"{blog.get('url') or 'https://blog.naver.com/xuenxu'}/{pid}",
            "summary": [s for s in (item.get("summary") or []) if str(s).strip()][:2],
        })
    hits.sort(key=lambda h: h["published"], reverse=True)
    return hits[:2]


def _num_text(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value or "")


def _shares_short(value) -> str:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return ""
    if n >= 100000000:
        return f"{round(n / 10000000) / 10:g}억"
    if n >= 10000:
        return f"{round(n / 10000):,}만"
    return f"{n:,}"


def _lk_date(day: dt.date, ref: dt.date) -> str:
    """타임라인 날짜 — 같은 해면 '12/11(금)', 다음 해면 '27.1.11(월)'."""
    md = f"{day.month}/{day.day}({'월화수목금토일'[day.weekday()]})"
    return md if day.year == ref.year else f"{str(day.year)[2:]}.{day.month}.{day.day}({'월화수목금토일'[day.weekday()]})"


def lockup_card(rec: dict, ref: dt.date) -> str:
    """상장 후 보호예수(의무보유) 해제 일정 카드 — 확인된 값이 있을 때만."""
    lk = rec.get("lockup_calendar") or {}
    state = lk.get("state")
    if not state:
        return ""
    head = '<h2 class="sh">상장 후 보호예수(의무보유) 해제 일정</h2>'
    if state == "pending":
        return (head + '<p class="note">공모가가 확정되면 상장 후 보호예수 해제 일정을 함께 정리해 드려요. '
                '공모주 청약 일정은 위에서 확인할 수 있습니다.</p>')
    if state == "none":
        return head + '<p class="note">보호예수(의무보유) 대상이 없는 종목이에요(스팩·리츠 등).</p>'

    total = lk.get("totalShares")
    restricted = lk.get("restrictedShares")
    floatable = lk.get("floatableShares")
    if not restricted:
        return head + '<p class="note">주주별 해제 일정은 확인 중이에요.</p>'

    if total:
        summary = (f"공모후 <b>{_num_text(total)}</b>주 중 <b>{_num_text(restricted)}</b>주"
                   f"({lk.get('restrictedRate')}%)가 묶여 있어요")
        if floatable:
            summary += f" · 상장일 유통가능 <b>{_num_text(floatable)}</b>주({lk.get('floatableRate')}%)"
    else:
        summary = f"매각제한 <b>{_num_text(restricted)}</b>주가 묶여 있어요"

    events = [e for e in (lk.get("events") or []) if e.get("date")]
    rows = []
    for ev in events:
        day = parse_day(ev.get("date"))
        if not day:
            continue
        tag = {"float": "is-float", "commit": "is-commit"}.get(ev.get("kind"), "")
        qty = _shares_short(ev.get("shares"))
        pct = f"<i>{ev['rate']}%</i>" if ev.get("rate") is not None else ""
        note = f"<span class=\"lk-e-n\">{e(ev.get('dateNote'))}</span>" if ev.get("dateNote") else ""
        rows.append(
            f"<li class=\"lk-e {tag}\">"
            f"<span class=\"lk-e-d\">{e(_lk_date(day, ref))}</span>"
            f"<span class=\"lk-e-l\">{e(ev.get('label'))}</span>"
            f"<span class=\"lk-e-q\">{e(qty)} 주{pct}</span>{note}</li>")

    body = f'<p class="lk-sum">{summary}</p>'
    if rows:
        body += f'<ul class="lk">{"".join(rows)}</ul>'
    elif lk.get("listingDate"):
        body += '<p class="note">확인된 해제 일정이 아직 없어요.</p>'
    else:
        periods = []
        for h in lk.get("holders") or []:
            label = h.get("group") or ""
            per = str(h.get("periodLabel") or "").lstrip("~≈약 ")
            if label and per and per not in periods:
                periods.append(f"{label} {per}")
        tail = (". 공시된 매각제한기간은 " + ", ".join(periods[:4]) + "입니다.") if periods else "."
        body += '<p class="note">상장일이 확정되면 날짜와 함께 보여 드려요' + tail + "</p>"

    if lk.get("unconfirmedShares"):
        body += (f'<p class="lk-f">일부 주주 일정은 확인 중이에요(' 
                 f'{_num_text(lk["unconfirmedShares"])}주).</p>')
    body += ('<p class="lk-f">해제일은 공시된 매각제한기간을 상장일에 더해 계산한 값이에요. '
             '실제 반환일은 휴일·회사 사정으로 달라질 수 있어요. '
             '<b>확약</b>은 수요예측 때 확약한 신청수량이라 실제 배정과 다를 수 있고, '
             '우리사주조합은 예탁일 기준이라 날짜를 계산하지 않았어요.'
             + (" 지난 수집값이에요." if lk.get("stale") else "") + '</p>')
    return head + f'<div class="lkc">{body}</div>'


def render_page(rec: dict, ref: dt.date, ipo: dict, related: list[dict],
                insights: list[dict]) -> str:
    name = rec["name"]
    title = build_title(rec)
    desc = build_description(rec)
    url = rec["url"]
    updated = str(ipo.get("updatedAt") or "")[:19] or f"{ref.isoformat()}T06:13:00+09:00"
    data_date = ref.isoformat()

    status = rec["status"]
    badges = [f"<span class=\"badge is-{status['key']}\">{e(status['label'])}</span>"]
    if status.get("sub"):
        badges.append(f"<span class=\"badge is-soft\">{e(status['sub'])}</span>")
    market_bits = [b for b in (rec.get("market"), rec.get("sector")) if b]
    if market_bits:
        badges.append(f"<span class=\"badge is-soft\">{e(' · '.join(market_bits))}</span>")

    h1_sub = "공모주 청약 일정" if (rec.get("start") or rec.get("period_label")) else "상장일·공모가"
    if status["key"] == "cancel":
        h1_sub = "공모주 청약 철회"
    lead_value = rec.get("price") or ""
    lead_note = rec.get("price_note") or ""
    if lead_note and ("확정" in lead_value or "희망" in lead_value):
        lead_note = ""
    elif not lead_note and "확정" in lead_value:
        lead_note = ""
    lead = ""
    if lead_value:
        lead = (f"<div class=\"lead\"><b>{e(lead_value)}</b>"
                + (f"<span>{e(lead_note)}</span>" if lead_note else "") + "</div>")
    lead_sub = ""
    if rec.get("period_label"):
        lead_sub = f"<p class=\"lead-sub\">청약 {e(rec['period_label'])}</p>"
    elif rec.get("listing_label"):
        lead_sub = f"<p class=\"lead-sub\">상장 {e(rec['listing_label'])}</p>"

    dep = rec.get("deposit")
    dep_html = ""
    if dep:
        chips = []
        if dep.get("shares_label"):
            chips.append(f"<em>{e(dep['shares_label'])}</em>")
        if dep.get("spac"):
            chips.append("<em>증거금 100%</em>")
        basis = ""
        if dep.get("basis"):
            basis = (f"<p class=\"dep-b\">{e(dep['basis'])}</p>" if dep.get("confirmed")
                     else f"<p class=\"dep-b\">{e(dep['basis'])} · 최소 주수는 증권신고서 확인 전까지 10주 기준 추정</p>"
                     if dep.get("shares_estimated") else f"<p class=\"dep-b\">{e(dep['basis'])}</p>")
        dep_html = ("<div class=\"dep\"><div class=\"dep-k\">균등 최소 청약 증거금</div>"
                    f"<div class=\"dep-v\"><b>{e(dep['label'])}</b>{''.join(chips)}</div>{basis}</div>")

    # 상장일이 아직 공시되지 않은 종목은 줄을 빼는 대신 '미정 (공시 전)'으로 답합니다.
    listing_text = (e(rec.get("listing_label")) or ("미정 (공시 전)"
                    if rec["status"]["key"] != "cancel" else ""))
    rows = [
        _row("청약 기간", e(rec["period_label"])),
        _row("주관사", e(rec.get("brokers"))),
        _row("공모가", e(rec.get("price")),
             e(rec.get("price_note")) if rec.get("price_note") and "확정" not in str(rec.get("price_note")) else ""),
        _row("환불일", e(rec.get("refund_label"))),
        _row("상장일", listing_text),
        _row("기관 경쟁률", e(rec.get("competition"))),
    ]
    spec = _dl(rows)

    rows2 = [
        _row("시가총액", e(rec.get("market_cap"))),
        _row("의무보유확약", e(rec.get("lockup"))),
        _row("균등 배정 물량", e(rec.get("equal_shares"))),
        _row("청약 수수료", e(rec.get("fee"))),
        _row("풀청약 금액", e(rec.get("full_subscription"))),
        _row("예상 비례 경쟁률", e(rec.get("pro_rata"))),
        _row("상장일 유통물량", e(rec.get("float_summary"))),
    ]
    spec2 = _dl(rows2)

    opinion = str(rec.get("opinion") or "").strip()
    opinion_html = ""
    if opinion and not unknown(opinion):
        opinion_html = ("<h2 class=\"sh\">마이돈 한줄 코멘트</h2>"
                        f"<p class=\"cmt\">{e(opinion)}</p>")

    cancel_html = ""
    if rec.get("cancel_reason"):
        cancel_html = ("<h2 class=\"sh\">철회 안내</h2>"
                       f"<p class=\"cmt\">{e(rec['cancel_reason'])}</p>")

    others_html = ""
    related = [r for r in related if r["name"] != name][:8]
    if related:
        items = []
        for r in related:
            when = r.get("period_label") or r.get("listing_label") or ""
            mk = r.get("market") or ""
            items.append(
                f"<a href=\"/ipo/{e(r['slug'])}/\">"
                f"<span class=\"o-b\">{e(r['name'])}"
                + (f"<span class=\"o-mk\">{e(mk)}</span>" if mk else "")
                + f"</span><span class=\"o-when\">{e(when)}</span></a>")
        others_html = ("<h2 class=\"sh\">다른 공모주 일정</h2>"
                       f"<div class=\"others\">{''.join(items)}</div>")

    ins_html = ""
    if insights:
        blocks = []
        for it in insights:
            bullets = "".join(f"<li>{e(s)}</li>" for s in it.get("summary") or [])
            blocks.append(
                "<div class=\"ins-i\">"
                f"<div class=\"ins-top\"><span class=\"v{it.get('kind_class','')}\">{e(it['kind'])}</span>"
                f"<span>{e(it.get('source'))}</span><span>{e(it.get('published'))}</span></div>"
                f"<p class=\"ins-t\"><a href=\"{e(it['url'])}\" target=\"_blank\" rel=\"noopener noreferrer\">"
                f"{e(it['title'])} ↗</a></p>"
                + (f"<ul>{bullets}</ul>" if bullets else "")
                + "</div>")
        ins_html = ("<h2 class=\"sh\">관련 영상·블로그 요약</h2>"
                    f"<div class=\"ins\">{''.join(blocks)}</div>"
                    "<p class=\"note\">위 요약은 외부 채널이 공개한 내용을 그대로 옮긴 참고 자료이며, "
                    "마이돈의 의견이나 투자 권유가 아닙니다.</p>")

    faq = faq_pairs(rec, ref)
    faq_html = ""
    if faq:
        faq_html = ("<h2 class=\"sh\">자주 묻는 질문</h2><div class=\"faq\">"
                    + "".join(f"<div class=\"faq-i\"><p class=\"faq-q\">{e(q)}</p>"
                              f"<p class=\"faq-a\">{e(a)}</p></div>" for q, a in faq)
                    + "</div>")

    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage",
                "@id": url + "#webpage",
                "url": url,
                "name": title,
                "description": desc,
                "inLanguage": "ko-KR",
                "dateModified": updated,
                "isPartOf": {"@id": SITE + "/#website"},
                "publisher": {"@type": "Organization", "name": SITE_NAME, "url": SITE + "/"},
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "마이돈 공모주", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": name, "item": url},
                ],
            },
        ],
    }
    if faq:
        json_ld["@graph"].append({
            "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q,
                            "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq],
        })

    updated_label = str(ipo.get("updatedLabel") or "").strip()
    basis_line = f"{fmt_full(ref)}" + (f" {updated_label} 기준" if updated_label else " 기준")

    summary_inner = lead + lead_sub + dep_html
    summary_html = (f'<section class="card" aria-label="요약">{summary_inner}</section>'
                    if summary_inner.strip() else "")
    spec_head = f'<h2 class="sh">청약 정보</h2>{spec}' if spec else ""
    source_html = official_source_html(rec)
    extra_head = f'<h2 class="sh">종목 정보</h2>{spec2}' if spec2 else ""
    lockup_html = lockup_card(rec, ref)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>{e(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#f4f6f8">
<meta name="description" content="{e(desc)}">
<meta name="robots" content="index, follow, max-image-preview:large">
<link rel="canonical" href="{e(url)}">
<meta name="mydon:data-date" content="{e(data_date)}">
<meta name="mydon:stock" content="{e(name)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:locale" content="ko_KR">
<meta property="og:url" content="{e(url)}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{BANNER}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="800">
<meta property="og:image:height" content="280">
<meta property="og:image:alt" content="마이돈 — 오늘의 공모주 청약 일정 요약 배너">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(desc)}">
<meta name="twitter:image" content="{SITE}/icons/icon-512.png">
<link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png">
<link rel="apple-touch-icon" sizes="180x180" href="/icons/apple-touch-icon.png">
<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css">
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
window.dataLayer = window.dataLayer || [];
function gtag(){{dataLayer.push(arguments);}}
gtag('js', new Date());
gtag('config', '{GA_ID}');
</script>
<!-- Google AdSense — 사이트 소유권 확인 및 광고 게재 (퍼블리셔 ca-pub-4762132472898728). 사이트 승인 전에는 광고가 표시되지 않습니다. -->
<meta name="google-adsense-account" content="{ADSENSE_CLIENT}">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_CLIENT}" crossorigin="anonymous"></script>
<script type="application/ld+json">
{json.dumps(json_ld, ensure_ascii=False, indent=2)}
</script>
<style>
{CSS}
</style>
</head>
<body>
<div class="wrap">

  <div class="top">
    <a class="brand" href="/">
      <svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">
        <rect width="20" height="20" rx="5.2" fill="currentColor"/>
        <rect x="4.5" y="10.6" width="2.5" height="5" rx="1.1" fill="#fff"/>
        <rect x="8.75" y="7.8" width="2.5" height="7.8" rx="1.1" fill="#fff"/>
        <rect x="13" y="4.9" width="2.5" height="10.7" rx="1.1" fill="#fff"/>
      </svg>
      마이돈 · 공모주
    </a>
    <span class="top-date">{e(basis_line)}</span>
  </div>

  <nav class="bc" aria-label="위치">
    <a href="/">마이돈 홈</a><span aria-hidden="true">›</span><span>{e(name)}</span>
  </nav>

  <header>
    <h1>{e(name)}<span class="h1-sub">{e(h1_sub)}</span></h1>
    <div class="badges">{''.join(badges)}</div>
  </header>

  <a class="cta is-ghost" href="{SITE}/">← 오늘 전체 공모주 브리핑 보기</a>

  {summary_html}

  {spec_head}
  {source_html}
  {extra_head}
  {lockup_html}
  {opinion_html}
  {cancel_html}
  {faq_html}
  {ins_html}
  {others_html}

  <a class="cta" href="{SITE}/">오늘 전체 공모주 브리핑 보기 →</a>

  <p class="note"><b>투자 권유가 아닙니다.</b> 이 페이지는 공개된 공모주 청약 일정을 정리한 정보이며,
  청약 여부와 투자 판단·책임은 투자자 본인에게 있습니다. 일정·공모가는 당일에도 바뀔 수 있으니
  청약 전 증권사 앱과 증권신고서에서 다시 확인하세요.</p>
  <p class="src">일정 출처: 38커뮤니케이션 공모주 청약일정 · 매일 평일 06:13 · 16:13 갱신</p>

  <footer class="foot">
    <span>{e(basis_line)}</span>
    <nav class="foot-nav" aria-label="사이트 안내">
      <a href="{SITE}/about/">서비스 소개</a>
      <a href="{SITE}/privacy/">개인정보처리방침</a>
      <a href="{SITE}/">마이돈 공모주 홈</a>
    </nav>
  </footer>
</div>
</body>
</html>
"""
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", html).rstrip() + "\n"


# ────────────────────────────────────────────── sitemap
def page_stock_name(path: str) -> str | None:
    """폴더를 쓰고 있는 종목명 — 로마자가 같은 다른 종목과 폴더가 겹치지 않게 합니다."""
    try:
        with open(path, encoding="utf-8") as fp:
            head = fp.read(4000)
    except OSError:
        return None
    m = re.search(r'<meta name="mydon:stock" content="([^"]*)"', head)
    return m.group(1) if m else None


def page_data_date(path: str) -> dt.date | None:
    """생성된 페이지에 박아 둔 기준일(meta mydon:data-date) — sitemap lastmod 의 근거."""
    try:
        with open(path, encoding="utf-8") as fp:
            head = fp.read(4000)
    except OSError:
        return None
    m = re.search(r'<meta name="mydon:data-date" content="(\d{4}-\d{2}-\d{2})"', head)
    return dt.date.fromisoformat(m.group(1)) if m else None


def existing_sitemap_dates(path: str) -> dict[str, str]:
    """기존 sitemap.xml 의 loc → lastmod (과거 종목의 갱신일을 유지하기 위해)."""
    try:
        with open(path, encoding="utf-8") as fp:
            body = fp.read()
    except OSError:
        return {}
    out = {}
    for block in re.findall(r"<url>(.*?)</url>", body, re.S):
        loc = re.search(r"<loc>(.*?)</loc>", block)
        lastmod = re.search(r"<lastmod>(\d{4}-\d{2}-\d{2})</lastmod>", block)
        if loc and lastmod:
            out[loc.group(1).strip()] = lastmod.group(1)
    return out


def build_sitemap(entries: list[dict], root_lastmod: str, old_dates: dict[str, str]) -> str:
    """entries: [{loc, lastmod, changefreq, priority}] — root 는 호출 쪽에서 맨 앞에 넣습니다."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for item in entries:
        lastmod = item.get("lastmod") or old_dates.get(item["loc"]) or root_lastmod
        lines += [
            "  <url>",
            f"    <loc>{e(item['loc'])}</loc>",
            f"    <lastmod>{lastmod}</lastmod>",
            f"    <changefreq>{item.get('changefreq', 'weekly')}</changefreq>",
            f"    <priority>{item.get('priority', '0.8')}</priority>",
            "  </url>",
        ]
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


# ────────────────────────────────────────────── 실행
def generate(data_path: str, out_dir: str, sitemap_path: str, insights_path: str,
             dry_run: bool = False, lockup_path: str | None = None) -> dict:
    with open(data_path, encoding="utf-8") as fp:
        data = json.load(fp)
    insights = {}
    if insights_path and os.path.exists(insights_path):
        try:
            with open(insights_path, encoding="utf-8") as fp:
                insights = json.load(fp)
        except (OSError, ValueError):
            insights = {}

    # 보호예수 해제 일정(lockup.json) — 없어도 페이지는 그대로 나옵니다.
    lockup = {}
    lockup_file = lockup_path or os.path.join(os.path.dirname(os.path.abspath(data_path)), "lockup.json")
    if lockup_file and os.path.exists(lockup_file):
        try:
            with open(lockup_file, encoding="utf-8") as fp:
                lockup = json.load(fp)
        except (OSError, ValueError):
            lockup = {}

    records, ref, ipo = build_records(data, lockup=lockup)
    if not records:
        print("종목이 없습니다 — 페이지를 만들지 않습니다.", file=sys.stderr)
        return {"written": 0, "kept": 0, "removed": 0, "records": 0}

    related_pool = sorted(records, key=lambda r: (
        0 if r["status"]["key"] == "live" else 1 if r["status"]["key"] == "soon" else 2,
        r.get("start") or r.get("listing") or dt.date.max))
    slug_owner: dict[str, str] = {}
    written = kept = 0

    def slug_taken(slug: str, name: str) -> bool:
        """이 slug 를 이미 다른 종목이 쓰고 있는가 — 이번 목록이든 남아 있는 과거 페이지든."""
        if slug in slug_owner and slug_owner[slug] != name:
            return True
        owner = page_stock_name(os.path.join(out_dir, slug, "index.html"))
        return owner is not None and owner != name

    for rec in records:
        slug = rec["slug"]
        # 같은 slug 를 이미 다른 종목이 쓰고 있으면(로마자 표기 충돌) 번호를 붙입니다
        if slug_taken(slug, rec["name"]):
            n = 2
            while slug_taken(f"{slug}-{n}", rec["name"]):
                n += 1
            slug = f"{slug}-{n}"
            rec["slug"] = slug
            rec["url"] = f"{SITE}/ipo/{slug}/"
        slug_owner[slug] = rec["name"]

        path = os.path.join(out_dir, slug, "index.html")
        html = render_page(rec, ref, ipo, related_pool, matching_insights(insights, rec["name"]))
        old = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fp:
                old = fp.read()
        if old == html:
            kept += 1
            continue
        written += 1
        if not dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fp:
                fp.write(html)

    # ── 히스토리: 폴더에 남아 있는 과거 종목 페이지(이번 data.json 에 없음)도 sitemap 에 유지
    current = {rec["slug"]: rec for rec in records}
    history: list[dict] = []
    if os.path.isdir(out_dir):
        for entry in sorted(os.listdir(out_dir)):
            path = os.path.join(out_dir, entry, "index.html")
            if not os.path.isfile(path) or entry in current:
                continue
            history.append({"slug": entry, "name": page_stock_name(path),
                            "loc": f"{SITE}/ipo/{entry}/", "lastmod": (
                                page_data_date(path).isoformat() if page_data_date(path) else None),
                            "changefreq": "yearly", "priority": "0.5"})

    entries = [{"loc": SITE + "/", "lastmod": ref.isoformat(),
                "changefreq": "daily", "priority": "1.0"}]
    # 사이트 안내 정적 페이지 — lastmod 를 비워 두면 기존 sitemap 의 날짜를 유지하고,
    # 처음 들어갈 때만 이번 기준일로 기록된다(매일 갱신처럼 보이지 않게).
    entries += [{"loc": SITE + "/about/", "changefreq": "monthly", "priority": "0.4"},
                {"loc": SITE + "/privacy/", "changefreq": "yearly", "priority": "0.3"}]
    for rec in sorted(records, key=lambda r: (r.get("start") or r.get("listing") or dt.date.max)):
        entries.append({"loc": rec["url"], "lastmod": ref.isoformat(),
                        "changefreq": "daily" if rec["status"]["key"] in ("live", "closed") else "weekly",
                        "priority": "0.8"})
    entries += history
    old_dates = existing_sitemap_dates(sitemap_path)
    root_lastmod = ref.isoformat()
    if old_dates.get(SITE + "/") and old_dates[SITE + "/"] > root_lastmod:
        root_lastmod = old_dates[SITE + "/"]
    entries[0]["lastmod"] = root_lastmod
    xml = build_sitemap(entries, root_lastmod, old_dates)

    old_xml = None
    if os.path.exists(sitemap_path):
        with open(sitemap_path, encoding="utf-8") as fp:
            old_xml = fp.read()
    sitemap_written = old_xml != xml
    if sitemap_written and not dry_run:
        with open(sitemap_path, "w", encoding="utf-8") as fp:
            fp.write(xml)

    print(f"종목 {len(records)}건 · 새로 쓴 페이지 {written} · 그대로 둔 페이지 {kept} · "
          f"과거 페이지 유지 {len(history)}")
    if sitemap_written:
        print(f"sitemap.xml 갱신 — URL {len(entries)}개")
    else:
        print("sitemap.xml 변화 없음")

    # ── slug 표: 화면(app.js)이 종목 카드를 개별 공유할 때 쓰는 {종목명: slug}.
    # 로마자가 겹쳐 '-2' 가 붙은 폴더까지 실제 주소 그대로라 404 가 나지 않습니다.
    slug_map = {rec["name"]: rec["slug"] for rec in records}
    for item in history:
        if item.get("name"):
            slug_map.setdefault(item["name"], item["slug"])
    slug_map = dict(sorted(slug_map.items()))
    slug_path = os.path.join(out_dir, "slugs.json")
    slug_body = json.dumps(slug_map, ensure_ascii=False, indent=1) + "\n"
    old_slugs = None
    if os.path.exists(slug_path):
        with open(slug_path, encoding="utf-8") as fp:
            old_slugs = fp.read()
    slugs_written = old_slugs != slug_body
    if slugs_written and not dry_run:
        with open(slug_path, "w", encoding="utf-8") as fp:
            fp.write(slug_body)
    if slugs_written:
        print(f"slugs.json 갱신 — 종목 {len(slug_map)}개")

    if dry_run:
        print("--dry-run: 파일을 쓰지 않았습니다.")
    return {"written": written, "kept": kept, "removed": 0,
            "records": len(records), "history": len(history), "sitemap": sitemap_written,
            "slugs": slugs_written}


def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(here, "data.json"))
    ap.add_argument("--out", default=os.path.join(here, "ipo"))
    ap.add_argument("--sitemap", default=os.path.join(here, "sitemap.xml"))
    ap.add_argument("--insights", default=os.path.join(here, "insights.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    generate(args.data, args.out, args.sitemap, args.insights, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
