#!/usr/bin/env python3
"""홈(index.html) 정적 프리렌더 — 첫 화면을 빈 JS 셸이 아니라 실제 공모주 텍스트로 채웁니다.

왜 필요한가
  index.html 의 본문은 app.js 가 data.json·insights.json 을 fetch 해 그리기 전까지
  `오늘의 공모주를 정리하고 있어요…` 한 줄뿐이었습니다. 그래서 검색엔진(구글봇)과
  느린 첫 로딩에서는 빈 셸로 보였습니다. 이 스크립트는 data.json · insights.json 으로
  같은 내용을 **정적 HTML** 로 미리 넣어 두고, app.js 는 지금처럼 로드되면 그 영역을
  자기 것으로 다시 그립니다(하이드레이션). 즉 화면 동작·탭·푸시·다크모드·?date= 테스트는
  전혀 바뀌지 않고, JS 가 오기 전/없는 환경에서도 오늘 청약·상장·다음 주 일정과
  `/ipo/{slug}/` 내부 링크가 보입니다.

어디에 넣나 (app.js 가 통째로 다시 그리는 영역만 건드립니다 — 이중 렌더 방지)
  index.html 의 주석 표식 사이만 다시 채웁니다. 표식이 없으면 아래 앵커의 첫 자리에 만듭니다.
    · `#ipo-body`            ← 오늘 청약 카드 / 오늘 상장 카드 / (주말) 다음 주 청약 미리보기
    · `#today-insight`       ← insights.json today 요약 (overview·공통·상반)
    · `#weekly-insight`      ← insights.json weekly 요약
    · `#ben-count`           ← 지금 챙길 혜택 건수(기간 지난 것 제외)
  표식 밖(헤더·탭·푸터·설정 시트 등)은 한 글자도 바꾸지 않습니다.

값 규칙은 generate_ipo_pages.py(app.js 와 같은 규칙을 쓰는 생성기)에서 가져옵니다 —
slugify · parse_day · offer_price · deposit_of · fmt_md. 그래야 홈의 정적 카드와
종목 상세 페이지·JS 카드가 같은 숫자를 말합니다.

usage
  python3 scripts/prerender_index.py                 # 현재 data.json·insights.json 으로 다시 채움
  python3 scripts/prerender_index.py --check         # 파일을 쓰지 않고 검증만(표식·본문 확인)
  python3 scripts/prerender_index.py --date 2026-12-12   # 기준일 고정(테스트)
  python3 scripts/prerender_index.py --root <저장소 루트>

  Actions(수집 워크플로)에서는 fetch_ipo_feeds.py · fetch_listing_price.py 가 종목 페이지를
  다시 만든 직후 이 스크립트를 호출하고 index.html 을 직접 스테이징합니다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import generate_ipo_pages as gen  # noqa: E402  (scripts/ 의 생성기 — 값 규칙을 공유)

KST = dt.timezone(dt.timedelta(hours=9))
SITE = gen.SITE
INDEX_NAME = "index.html"

# ── index.html 안의 표식 ─────────────────────────────────────────────
# 표식 이름을 영역별로 달리해 한 곳만 다시 채울 수 있게 합니다.
MARK = {
    "ipo": ("<!-- PRERENDER:IPO-BODY:START -->", "<!-- PRERENDER:IPO-BODY:END -->"),
    "today": ("<!-- PRERENDER:TODAY-INSIGHT:START -->", "<!-- PRERENDER:TODAY-INSIGHT:END -->"),
    "weekly": ("<!-- PRERENDER:WEEKLY-INSIGHT:START -->", "<!-- PRERENDER:WEEKLY-INSIGHT:END -->"),
}
# 표식이 처음 들어갈 때의 자리 — index.html 의 원래 뼈대 그대로.
ANCHOR = {
    "ipo": ('<div id="ipo-body">', "</div>"),
    "today": ('<div id="today-insight" aria-live="polite">', "</div>"),
    "weekly": ('<div id="weekly-insight" aria-live="polite">', "</div>"),
}
INDENT = "        "                      # #ipo-body 안쪽 들여쓰기(8칸)
BEN_COUNT_RE = re.compile(r'(<span id="ben-count">)(\d*)(</span>)')
# 날짜·갱신 시각 — JS 가 오기 전에는 '—' 로 비어 보이던 글자(app.js 가 곷 다시 씁니다).
DATELINE_RE = re.compile(r'(<span id="dateline">)[^<]*(</span>)')
UPDATED_RE = re.compile(r'(<span[^>]*id="updated"[^>]*>)[^<]*(</span>)')

# 값이 비었거나 '미정·확인 필요'면 화면에서 뺀다(app.js display 규칙과 같은 결).
_UNKNOWN_RE = re.compile(r"^(미정.*|확인\s*(필요|못|전)|-+|tbd|n/?a)$", re.I)


# ── 작은 도구 ───────────────────────────────────────────────────────
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def has(value) -> bool:
    s = str("" if value is None else value).strip()
    return bool(s) and not _UNKNOWN_RE.match(s)


def norm_name(value) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def today_kst() -> dt.date:
    return dt.datetime.now(KST).date()


def parse_date_arg(value: str | None, ref: dt.date | None = None) -> dt.date:
    if not value:
        return ref or today_kst()
    day = gen.parse_day(value, ref or today_kst())
    if not day:
        raise SystemExit(f"--date 형식이 올바르지 않습니다: {value}")
    return day


def kor_day(day: dt.date) -> str:
    """'2026년 12월 12일 토요일' (app.js korDay)."""
    return f"{day.year}년 {day.month}월 {day.day}일 {_WEEKDAYS_KO[day.weekday()]}요일"


_WEEKDAYS_KO = "월화수목금토일"


def short_day(day: dt.date | None, ref: dt.date | None = None) -> str:
    """'12/12(토)' — fmt_md 에서 '(토)'까지 그대로 씁니다(앱과 같은 표기)."""
    return gen.fmt_md(day, ref)


def won_short(value: int | float | None) -> str:
    """89000 → 8.9만원 · 99000 → 9.9만원 · 8250 → 8,250원 (app.js wonShort)."""
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return "0원"
    if v <= 0:
        return "0원"

    def tenths(n: float) -> str:
        return f"{round(n, 1):.1f}".replace(".0", "")

    if v >= 100_000_000:
        return tenths(v / 100_000_000) + "억원"
    if v >= 10_000:
        return tenths(v / 10_000) + "만원"
    return f"{int(round(v)):,}원"


def month_day(value) -> str:
    """'2026-12-11' · '12/11(금)' → '12/11' (app.js mdd)."""
    s = str(value or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{int(m.group(2))}/{m.group(3)}"
    return re.sub(r"\([일월화수목금토]\)", "", s).strip()


def period_day(start: dt.date | None, end: dt.date | None, today: dt.date):
    """청약 기간 중 오늘 위치 → ('2일차 · 마감', 'is-close') / None (app.js periodDay)."""
    if not start or not today:
        return None
    e = end or start
    if today < start or today > e:
        return None
    if start == e:
        return ("오늘 마감", "is-close")
    day_no = (today - start).days + 1
    if today == e:
        return (f"{day_no}일차 · 마감", "is-close")
    return (f"{day_no}일차", "is-day")


def dday_text(target: dt.date | None, base: dt.date):
    """(텍스트, cls) — 오늘 마감 / D-2 / 마감 (app.js dday)."""
    if not target:
        return None
    diff = (target - base).days
    if diff < 0:
        return ("마감", "off")
    if diff == 0:
        return ("오늘 마감", "hot")
    if diff <= 7:
        return (f"D-{diff}", "hot")
    return (f"D-{diff}", "")


def insight_stamp(value) -> str:
    """'2026-12-12T10:31:53+09:00' → '2026. 12. 12. 오후 10:31' (ko-KR 표기, KST)."""
    s = str(value or "")
    try:
        when = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return month_day(s)
    if when.tzinfo is None:
        when = when.replace(tzinfo=KST)
    when = when.astimezone(KST)
    half = "오전" if when.hour < 12 else "오후"
    hour12 = when.hour % 12 or 12
    return f"{when.year}. {when.month}. {when.day}. {half} {hour12}:{when.minute:02d}"


# ── 링크 — app.js stockHref 와 같게 ipo/slugs.json 에 있는 종목만 링크합니다(404 방지) ──
def name_link(name, slugs: dict, cls: str = "", arrow: bool = False, tag: str = "span") -> str:
    label = str(name or "").strip()
    href = ""
    if label and isinstance(slugs, dict) and label in slugs:
        href = f"/ipo/{slugs[label]}/"
    if not href:
        return f'<{tag}{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}>{esc(label)}</{tag}>'
    klass = ((cls + " ") if cls else "") + "nm-link" + (" nm-go" if arrow else "")
    return (
        f'<a class="{klass}" href="{esc(href)}"'
        f' aria-label="{esc(label + " 상세 페이지 — 청약 일정·최소증거금")}">{esc(label)}</a>'
    )


# ── 증거금 ─────────────────────────────────────────────────────────
def shares_label(value) -> str:
    """20 → '20주' · '20주' → '20주' · '10주 추정' → 그대로."""
    s = str(value if value is not None else "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d+", s):
        return s + "주"
    return s


def deposit_info(item: dict, rec: dict | None) -> dict:
    """카드 한 종목의 균등 최소증거금 — data.json 의 minEqual 우선,
    없으면 생성기(deposit_of)가 같은 규칙으로 계산한 값."""
    out = {"brokers": [], "label": "", "shares": "", "basis": "",
           "amount": None, "estimated": False, "spac": False}
    m = item.get("minEqual") if isinstance(item.get("minEqual"), dict) else None
    if m:
        out["basis"] = str(m.get("basis") or "").strip()
        brokers = m.get("brokers")
        if isinstance(brokers, list):
            for b in brokers:
                if not isinstance(b, dict):
                    continue
                out["brokers"].append({
                    "name": str(b.get("name") or "").strip(),
                    "deposit": str(b.get("deposit") or "").strip(),
                    "shares": shares_label(b.get("shares")),
                })
        if has(m.get("deposit")):
            out["label"] = str(m.get("deposit")).strip()
            out["shares"] = shares_label(m.get("shares"))
            parsed = gen.offer_price(out["label"])
            out["amount"] = parsed["value"] if parsed else None
        out["spac"] = "100%" in out["basis"]
    if not out["label"] and not out["brokers"] and rec:
        d = gen.deposit_of(rec) or {}
        out["label"] = str(d.get("label") or "").strip()
        out["shares"] = str(d.get("shares_label") or "").strip()
        out["basis"] = str(d.get("basis") or "").strip()
        out["amount"] = d.get("amount")
        out["estimated"] = bool(d.get("price_estimated"))
        out["spac"] = bool(d.get("spac"))
    return out


def deposit_html(dep: dict) -> str:
    if dep.get("brokers"):
        body = ""
        for b in dep["brokers"]:
            bits = ""
            if has(b["name"]):
                bits += f'<em>{esc(b["name"])}</em>'
            if has(b["deposit"]):
                bits += f'<b>{esc(b["deposit"])}</b>'
            if has(b["shares"]):
                bits += f'<span class="sh">{esc(b["shares"])}</span>'
            if bits:
                body += f'<span class="bi">{bits}</span>'
    elif has(dep.get("label")):
        shares = f'<span class="sh">{esc(dep["shares"])}</span>' if has(dep.get("shares")) else ""
        body = f'<span class="bi"><b>{esc(dep["label"])}</b>{shares}</span>'
    else:
        return ""
    if not body:
        return ""
    title = f' title="{esc(dep["basis"])}"' if has(dep.get("basis")) else ""
    return f'<div class="deposit"{title}><span class="dk">주관사별 최소증거금</span>{body}</div>'


def deposit_text(dep: dict, prefix: str = "wk") -> str:
    """'균등 약 10만원 50주' — 주말 미리보기 한 줄 (app.js depositText)."""
    if not dep or not dep.get("amount"):
        return ""
    approx = "약 " if dep.get("estimated") else ""
    shares = dep.get("shares") or ""
    tag = ""
    if shares and shares != "10주":
        cls = f"{prefix}-est" if "추정" in shares else f"{prefix}-shares"
        tag = f' <span class="{cls}">{esc(shares)}</span>'
    return f'균등 {approx}{won_short(dep["amount"])}{tag}'


# ── 카드 ───────────────────────────────────────────────────────────
def spec_html(pairs) -> str:
    bits = []
    for label, value, strong in pairs:
        if not has(value):
            continue
        v = f"<b>{esc(value)}</b>" if strong else esc(value)
        bits.append(f'<span class="hs"><em>{esc(label)}</em>{v}</span>')
    if not bits:
        return ""
    return '<div class="hspec">' + '<i aria-hidden="true">·</i>'.join(bits) + "</div>"


def next_band(ipo: dict, today: dt.date, slugs: dict, skip_sub: bool = False) -> str:
    """히어로 하단 띠 — 다음 청약 D-day · 다음 상장 (app.js nextBand)."""
    rows = ""
    nxt = ipo.get("next") if not skip_sub else None
    if isinstance(nxt, dict) and has(nxt.get("name")):
        start, _ = gen.parse_period(nxt.get("period"), today)
        dd = dday_text(start, today)
        subs = [str(v).strip() for v in (nxt.get("price"), nxt.get("brokers"), nxt.get("memo")) if has(v)]
        rows += '<div class="nrow"><span class="nk">다음 청약</span>' + \
            name_link(nxt.get("name"), slugs, tag="b") + \
            (f'<span class="dday {dd[1]}">{esc(dd[0])}</span>' if dd else "") + \
            (f'<span class="nd">{esc(nxt.get("period"))}</span>' if has(nxt.get("period")) else "") + \
            "</div>"
        if subs:
            rows += f'<div class="nrow is-sub"><span class="nd">{esc(" · ".join(subs))}</span></div>'
    listing = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
    if listing and not listing.get("hasListing"):
        hint = re.sub(r"^오늘\s*신규?\s*상장\s*(이\s*)?없(음|습니다)?\s*[—–\-:·]?\s*", "",
                      str(listing.get("body") or "").strip())
        hint = re.sub(r"^다음은\s*", "", hint).strip()
        if hint:
            rows += f'<div class="nrow is-sub"><span class="nk is-list">다음 상장</span>' \
                    f'<span class="nd">{esc(hint)}</span></div>'
    return f'<div class="hero-next">{rows}</div>' if rows else ""


def subscribe_card(item: dict, ipo: dict, today: dt.date, slugs: dict, rec: dict | None) -> str:
    """오늘 청약 카드 — app.js heroCard 와 같은 뼈대(체크·공유 버튼만 정적이라 뺍니다)."""
    day = str(item.get("dayBadge") or "").replace("청약", "", 1).strip()
    if day:
        day_bit = (day, "is-close" if "마감" in day else "is-day")
    else:
        start, _end = gen.parse_period(item.get("period"), today)
        end = gen.parse_day(item.get("closeDate"), today) or _end
        day_bit = period_day(start, end, today)
    flag = f'<span class="flag {day_bit[1]}">오늘 청약 {esc(day_bit[0])}</span>' if day_bit \
        else '<span class="flag">오늘 청약</span>'
    listing = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
    flag += '<span class="flag is-list-on">오늘 상장 1건</span>' if listing.get("hasListing") \
        else '<span class="flag is-off">오늘 상장 없음</span>'

    price = re.sub(r"^확정\s*", "", str(item.get("price") or "").strip())
    price_html = ""
    if has(price):
        note = f'<span>{esc(item.get("priceNote"))}</span>' if has(item.get("priceNote")) else ""
        price_html = f'<div class="hprice"><b>{esc(price)}</b>{note}</div>'

    market = f'<span class="hmarket">{esc(item.get("market"))}</span>' if has(item.get("market")) else ""
    period = re.sub(r"\s*~\s*", "~", str(item.get("period") or "").strip())
    name = str(item.get("name") or "").strip()

    return (
        '<article class="hero">'
        f'<div class="flags">{flag}</div>'
        f'<div class="hname">{name_link(name, slugs, cls="hname-t", arrow=True)}{market}</div>'
        f'{price_html}'
        f'{deposit_html(deposit_info(item, rec))}'
        f'{spec_html([("청약", period, True), ("환불", item.get("refund"), False), ("주관", item.get("brokers"), False)])}'
        f'{next_band(ipo, today, slugs)}'
        "</article>"
    )


def empty_hero(ipo: dict, today: dt.date, slugs: dict) -> str:
    return (
        '<article class="hero is-empty">'
        '<div class="flags"><span class="flag is-off">오늘 청약 없음</span></div>'
        '<div class="hname sm">오늘은 청약하는 공모주가 없어요</div>'
        '<p class="hempty">다음 청약 일정과 지난 결론만 확인하세요.</p>'
        f'{next_band(ipo, today, slugs)}'
        "</article>"
    )


def price_band(listing: dict) -> str:
    band = str(listing.get("priceBand") or "").strip()
    if has(band) and not _UNKNOWN_RE.match(band):
        return band
    price = str(listing.get("ipoPrice") or "")
    if not price or re.search(r"[~∼]|희망", price):
        return ""
    digits = re.sub(r"[^0-9]", "", price)
    if not digits:
        return ""
    n = int(digits)
    if n <= 0:
        return ""
    return f"{n * 6 // 10:,}원 ~ {n * 4:,}원 (60~400%)"


def listing_card(listing: dict, ipo: dict, today: dt.date, slugs: dict) -> str:
    """오늘 상장 카드 — 큰 가격은 종가 → 직전 체결가 → 시초가, 장 전이면 '09:00 상장 예정'."""
    badge = re.sub(r"^오늘\s*상장\s*", "", str(listing.get("badge") or "").strip())
    last_price = listing.get("closePrice") or listing.get("earlyPrice") or listing.get("openPrice") or ""
    last_change = ""
    if has(listing.get("closePrice")):
        last_change = listing.get("closeChange") or ""
    elif has(listing.get("earlyPrice")):
        last_change = listing.get("earlyChange") or ""
    else:
        last_change = listing.get("openChange") or ""
    band = price_band(listing)
    if has(last_price):
        chg = ""
        if has(last_change):
            sign = "up" if str(last_change).strip().startswith("+") else \
                   ("down" if str(last_change).strip().startswith("-") else "flat")
            chg = f'<span class="chg {sign}">{esc(last_change)}</span>'
        price_html = f'<div class="hprice"><b>{esc(last_price)}</b>{chg}</div>'
    else:
        price_html = '<div class="hprice is-pre"><b>09:00 상장 예정</b>' + \
            (f'<span>가격제한폭 {esc(band)}</span>' if band else "") + "</div>"

    pairs = []
    if has(listing.get("ipoPrice")):
        pairs.append(("공모가", listing.get("ipoPrice"), True))
    last_is_open = not has(listing.get("closePrice")) and not has(listing.get("earlyPrice")) \
        and has(listing.get("openPrice"))
    if has(listing.get("openPrice")) and not last_is_open:
        pairs.append(("시초", listing.get("openPrice"), False))
    if has(listing.get("brokers")):
        pairs.append(("주관", listing.get("brokers"), False))

    points = listing.get("points") or []
    pts_html = ""
    if isinstance(points, list) and points:
        items = "".join(f"<li>{esc(p)}</li>" for p in points if has(p))
        if items:
            pts_html = f'<ul class="pts">{items}</ul>'

    tags = ""
    if has(listing.get("code")):
        tags += f'<span class="hmarket">{esc(listing.get("code"))}</span>'
    if has(listing.get("market")):
        tags += f'<span class="hmarket">{esc(listing.get("market"))}</span>'

    return (
        '<article class="hero is-list">'
        '<div class="flags"><span class="flag is-list">오늘 상장</span>'
        + (f'<span class="flag is-soft">{esc(badge)}</span>' if badge else "")
        + "</div>"
        f'<div class="hname">{name_link(listing.get("name"), slugs, cls="hname-t", arrow=True)}{tags}</div>'
        f"{price_html}"
        f"{spec_html(pairs)}"
        f"{pts_html}"
        f'{next_band(ipo, today, slugs, skip_sub=bool((ipo.get("subscribe") or [])))}'
        "</article>"
    )


def week_rows(ipo: dict, today: dt.date, recs: dict) -> tuple[dt.date, dt.date, list[dict]]:
    """다음 주(월~일) 청약 종목 — app.js weekPreview 와 같은 범위."""
    mon = today + dt.timedelta(days=(2 if today.weekday() == 5 else 1))
    end = mon + dt.timedelta(days=7)
    rows = []
    upcoming = ipo.get("upcoming") if isinstance(ipo.get("upcoming"), dict) else {}
    for it in upcoming.get("subscribe") or []:
        if not isinstance(it, dict) or not has(it.get("name")):
            continue
        start = gen.parse_day(it.get("start"), today)
        finish = gen.parse_day(it.get("end"), today) or start
        if not start or not (mon <= start < end):
            continue
        rec = recs.get(norm_name(it.get("name")))
        dep = deposit_info(it, rec)
        refund = gen.parse_day(it.get("refund"), today)
        rows.append({"item": it, "start": start, "end": finish,
                     "dep": dep, "until": refund or (finish + dt.timedelta(days=1)) if finish else None,
                     "refund": refund})
    rows.sort(key=lambda r: (r["start"], str(r["item"].get("name") or "")))
    return mon, end, rows


def weekend_card(ipo: dict, today: dt.date, slugs: dict, recs: dict) -> str:
    mon, end, rows = week_rows(ipo, today, recs)

    # 다음 주 균등 최소증거금 피크 — start ≤ d < 환불일 로 날짜별 합계의 최댓값
    days: dict[dt.date, dict] = {}
    for r in rows:
        dep = r["dep"]
        if not dep.get("amount") or not r["until"]:
            continue
        d = r["start"]
        while d < r["until"] and d < end:
            if d >= mon:
                cell = days.setdefault(d, {"amount": 0, "names": []})
                cell["amount"] += int(dep["amount"])
                name = str(r["item"].get("name") or "").strip()
                if name and name not in cell["names"]:
                    cell["names"].append(name)
            d += dt.timedelta(days=1)
    peak = None
    for key in sorted(days):
        if peak is None or days[key]["amount"] > peak[1]["amount"]:
            peak = (key, days[key])

    if rows:
        lis = []
        for r in rows:
            it = r["item"]
            when = short_day(r["start"], today)
            if r["end"] and r["end"] != r["start"]:
                when += "~" + short_day(r["end"], today)
            mid = ""
            if has(it.get("price")):
                mid += f'<span class="wk-price">{esc(it.get("price"))}</span>'
            dep_txt = deposit_text(r["dep"])
            if dep_txt:
                basis = r["dep"].get("basis") or ""
                title = f' title="{esc(basis)}"' if basis else ""
                mid += f'<span class="wk-dep"{title}>{dep_txt}</span>'
            sub = [str(v).strip() for v in (it.get("brokers"), it.get("market")) if has(v)]
            if r["refund"]:
                sub.append("환불 " + short_day(r["refund"], today))
            lis.append(
                '<li class="wk-i">'
                f'<div class="wk-top"><span class="wk-when">{esc(when)}</span>'
                f'{name_link(name=it.get("name"), slugs=slugs, cls="wk-name", arrow=True, tag="b")}'
                + ('<span class="wk-tag">스팩</span>' if it.get("spac") else "")
                + "</div>"
                + (f'<div class="wk-mid">{mid}</div>' if mid else "")
                + (f'<div class="wk-sub">{esc(" · ".join(sub))}</div>' if sub else "")
                + "</li>"
            )
        body = '<ul class="wk-list" id="wk-list">' + "".join(lis) + "</ul>"
    else:
        body = ('<p class="hempty wk-empty" id="wk-empty">다음 주에는 청약 예정 종목이 없어요.'
                ' 월요일 06:13 갱신 뒤 다시 확인하세요.</p>')

    peak_html = ""
    if peak:
        day, cell = peak
        names = cell["names"]
        head = "·".join(names[:3]) + (f' 외 {len(names) - 3}' if len(names) > 3 else "")
        peak_html = (
            '<div class="wk-cash" id="wk-cash">'
            '<span class="wk-k">다음 주 균등 최소증거금 피크</span>'
            f'<b class="wk-amt" id="wk-peak">약 {esc(won_short(cell["amount"]))}</b>'
            f'<span class="wk-day" id="wk-peak-when">{esc(short_day(day, today))}'
            + (f" · {len(names)}종목 겹침" if len(names) > 1 else "")
            + f" <em>{esc(head)}</em></span></div>"
        )

    as_of = month_day(ipo.get("date") or ipo.get("updatedAt") or today.isoformat())
    label = f"{short_day(mon, today)}~{short_day(mon + dt.timedelta(days=4), today)}"
    note = (f"{label} · " if rows else "") + f"직전 영업일({as_of}) 수집"

    return (
        '<article class="hero is-weekend" id="hero-weekend">'
        '<div class="flags"><span class="flag is-week">주말 휴장</span>'
        '<span class="flag is-next">다음 주 청약 미리보기</span></div>'
        f'<div class="hname sm">다음 주 청약 <b class="wk-cnt">{len(rows)}건</b></div>'
        f'<p class="hernote">{esc(note)}</p>'
        f"{body}{peak_html}"
        '<p class="wk-note">※ 최소 주수 확인 종목은 신고서 기준, 미확인은 10주 추정 · '
        "희망가 상단 · 일반 50%·스팩 100% · 스팩 포함</p>"
        "</article>"
    )


def source_line(ipo: dict) -> str:
    src = ipo.get("source") if isinstance(ipo.get("source"), dict) else {}
    if not has(src.get("url")):
        return ""
    label = str(src.get("label") or "38커뮤니케이션").strip()
    return (f'<div class="src">출처 <a href="{esc(src.get("url"))}" target="_blank" '
            f'rel="noopener">{esc(label)}</a></div>')


def ipo_body(data: dict, insights: dict, slugs: dict, today: dt.date) -> str:
    """#ipo-body — JS 없이도 보이는 오늘 요약."""
    ipo = data.get("ipo") if isinstance(data.get("ipo"), dict) else {}
    if not ipo:
        return '<div class="empty">오늘 공모주 정보가 아직 없어요.</div>'
    try:
        records, _ref, _ipo = gen.build_records(data, ref=today)
    except Exception:                                        # noqa: BLE001 - 값 계산 실패가 프리렌더를 막지 않게
        records = []
    recs = {norm_name(r.get("name")): r for r in records if isinstance(r, dict)}

    parts = []
    if today.weekday() >= 5:                                 # 토·일 — 다음 주 청약 미리보기
        parts.append(weekend_card(ipo, today, slugs, recs))
    else:
        subs = [s for s in (ipo.get("subscribe") or []) if isinstance(s, dict) and has(s.get("name"))]
        for item in subs:
            parts.append(subscribe_card(item, ipo, today, slugs, recs.get(norm_name(item.get("name")))))
        listing = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
        if listing.get("hasListing"):
            parts.append(listing_card(listing, ipo, today, slugs))
        if not subs and not listing.get("hasListing"):
            parts.append(empty_hero(ipo, today, slugs))
    parts.append(source_line(ipo))
    return "".join(p for p in parts if p)


def insight_html(summary, label: str) -> str:
    """#today-insight · #weekly-insight — app.js insightSummary 와 같은 구성."""
    if not isinstance(summary, dict) or not has(summary.get("overview")):
        return ""
    when = str(summary.get("writtenAt") or "")
    out = f'<p class="insight-meta">{esc(label)}<time datetime="{esc(when)}">' \
          f'{esc(insight_stamp(when))}</time> KST</p>'
    out += f'<p>{esc(summary.get("overview"))}</p>'
    if has(summary.get("common")):
        out += f'<p><strong>공통 의견</strong> · {esc(summary.get("common"))}</p>'
    if has(summary.get("contrasting")):
        out += f'<p><strong>상반된 의견</strong> · {esc(summary.get("contrasting"))}</p>'
    return out


def benefit_count(data: dict, today: dt.date) -> int:
    """지금 챙길 혜택(증권사) 건수 — 기간이 지난 항목 제외 (app.js render 와 같은 셈)."""
    live = 0
    for ev in data.get("benefits") or []:
        if not isinstance(ev, dict):
            continue
        if (ev.get("category") or "securities") != "securities":
            continue
        expires = gen.parse_day(ev.get("expiresAt"), today)
        if expires and expires < today:
            continue
        live += 1
    return live


# ── index.html 쓰기 ────────────────────────────────────────────────
def _block_with_marks(key: str, inner: str) -> str:
    """표식 + 본문. #ipo-body 는 여러 줄(들여쓰기), 인사이트는 한 줄 안에 붙입니다.

    #ipo-body 쪽은 START 줄 ~ END 줄만 돌려줍니다(앞뒤 줄바꿈 없이) — 삽입·교체 양쪽에서
    같은 모양을 쓰기 위해서입니다.
    """
    start, end = MARK[key]
    if not inner:
        return start + end
    if key == "ipo":
        body = "\n".join(INDENT + line if line.strip() else line for line in inner.splitlines())
        return "\n".join([INDENT + start, body, INDENT + end])
    return start + inner + end


def _replace_marked(page: str, key: str, inner: str) -> tuple[str, bool]:
    """표식 사이를 inner 로 바꿉니다(표식이 이미 있으면)."""
    start, end = MARK[key]
    i = page.find(start)
    j = page.find(end, i + 1) if i != -1 else -1
    if i == -1 or j == -1:
        return page, False
    if key == "ipo":
        # #ipo-body 는 줄 단위로 바꿉니다(앞뒤 줄바꿈까지 포함해 멱등으로).
        line_start = page.rfind("\n", 0, i) + 1
        line_end = page.find("\n", j)
        if line_end == -1:
            line_end = len(page)
        prev = page[line_start:line_end]
        block = _block_with_marks(key, inner)
        return page[:line_start] + block + page[line_end:], prev != block
    prev = page[i:j + len(end)]
    block = _block_with_marks(key, inner)
    return page[:i] + block + page[j + len(end):], prev != block


def _insert_marks(page: str, key: str, inner: str) -> tuple[str, bool]:
    """표식이 없을 때 앵커의 첫 자리에 만듭니다(처음 한 번)."""
    anchor_open, anchor_close = ANCHOR[key]
    i = page.find(anchor_open)
    if i == -1:
        return page, False
    body_at = i + len(anchor_open)
    close_at = page.find(anchor_close, body_at)
    if close_at == -1:
        return page, False
    block = _block_with_marks(key, inner)
    if key == "ipo":                       # <div id="ipo-body"> 아래 줄부터 표식을 둡니다
        return page[:body_at] + "\n" + block + "\n" + INDENT + page[close_at:], True
    return page[:body_at] + block + page[close_at:], True


def render_index(page: str, blocks: dict[str, str]) -> tuple[str, dict]:
    """index.html 문자열에 프리렌더 블록을 채워 돌려줍니다(멱등)."""
    stats = {}
    for key in ("ipo", "today", "weekly"):
        inner = blocks.get(key, "")
        new_page, changed = _replace_marked(page, key, inner)
        how = "replaced"
        if new_page == page and not changed and MARK[key][0] not in page:
            new_page, changed = _insert_marks(page, key, inner)
            how = "inserted"
        if new_page != page or changed:
            page = new_page
            stats[key] = how
        elif MARK[key][0] not in page:
            stats[key] = "missing"
    count = str(blocks.get("benefit_count", ""))
    if count:
        new_page, n = BEN_COUNT_RE.subn(lambda m: m.group(1) + count + m.group(3), page, count=1)
        if n:
            page = new_page
            stats["benefit_count"] = count

    # 날짜 줄·갱신 시각 — 비어 있는 '—' 대신 기준일을 적어 둘다(곷 app.js 가 다시 샅니다).
    for name, regex, value in (
        ("dateline", DATELINE_RE, blocks.get("dateline", "")),
        ("updated", UPDATED_RE, blocks.get("updated", "")),
    ):
        if not value:
            continue
        new_page, n = regex.subn(lambda m: m.group(1) + esc(value) + m.group(2), page, count=1)
        if n:
            page = new_page
            stats[name] = value
    return page, stats


def load_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return default


def build_blocks(root: Path, today: dt.date) -> tuple[dict[str, str], dict]:
    data = load_json(root / "data.json", None)
    if not isinstance(data, dict) or not isinstance(data.get("ipo"), dict):
        # 라이브러리로 부를 때(수집기 안) 프로세스를 끝내지 않도록 RuntimeError 로 올립니다.
        raise RuntimeError("data.json 을 읽을 수 없습니다 — index.html 을 건드리지 않습니다.")
    insights = load_json(root / "insights.json", {}) or {}
    slugs = load_json(root / "ipo" / "slugs.json", {}) or {}

    body = ipo_body(data, insights, slugs, today)
    ipo_block = data.get("ipo") or {}
    weekend = today.weekday() >= 5
    dateline = (f"{kor_day(today)} · 주말 휴장" if weekend
                else (str(data.get("dateLabel") or "").strip() or short_day(today)))
    stamp = str(data.get("updatedLabel") or ipo_block.get("updatedLabel") or "").strip()
    blocks = {
        "ipo": body,
        "today": insight_html(insights.get("today"), "작성 "),
        "weekly": insight_html(insights.get("weekly"), "최근 7일 요약 · 작성 "),
        "benefit_count": str(benefit_count(data, today)),
        "dateline": dateline,
        "updated": f"{stamp} 업데이트" if stamp else "",
    }
    meta = {
        "date": today.isoformat(),
        "weekend": today.weekday() >= 5,
        "links": len(re.findall(r'href="/ipo/[^"]+/"', body)),
        "chars": len(re.sub(r"<[^>]+>", "", body)),
        "has_today_insight": bool(blocks["today"]),
        "has_weekly_insight": bool(blocks["weekly"]),
    }
    return blocks, meta


def prerender(root: Path | str = ROOT, today: dt.date | None = None,
              dry_run: bool = False) -> dict:
    """index.html 을 다시 채웁니다. (stats dict 반환 — data.json 이 망가졌을 때만 RuntimeError)"""
    root = Path(root)
    day = today or today_kst()
    index_path = root / INDEX_NAME
    try:
        page = index_path.read_text(encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"index.html 을 읽지 못했습니다: {exc}"}
    blocks, meta = build_blocks(root, day)
    new_page, stats = render_index(page, blocks)
    changed = new_page != page
    if changed and not dry_run:
        index_path.write_text(new_page, encoding="utf-8")
    return {"ok": all(v != "missing" for v in stats.values()), "changed": changed, **meta, **stats}


def main() -> int:
    ap = argparse.ArgumentParser(description="index.html 정적 프리렌더")
    ap.add_argument("--root", default=str(ROOT), help="저장소 루트")
    ap.add_argument("--date", default="", help="기준일(YYYY-MM-DD). 없으면 오늘(KST)")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 결과만 확인")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    day = parse_date_arg(args.date)
    try:
        stats = prerender(root, day, dry_run=args.check)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if not args.quiet:
        print(json.dumps(stats, ensure_ascii=False, indent=1))
    if not stats.get("ok"):
        print("프리렌더 실패 — index.html 표식이 없습니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
