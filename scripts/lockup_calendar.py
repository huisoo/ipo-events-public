#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""상장 후 보호예수(의무보유) 해제 캘린더 — lockup.json 생성기 (API 키 불필요).

무엇으로 만드나
  38커뮤니케이션 종목 상세 페이지(`?o=v&no=`)의 두 표
    ① `4.공모후 유통가능 물량(보호예수, 상장후 유통주식수)`
       — 주주군별 매각제한물량과 매각제한기간(상장일 기준, 회사마다 1개월~3년)
    ② `수요예측결과` — 기관 의무보유확약 기간별(15일·1개월·3개월·6개월) 신청수량과 확약률

  해제일 = 상장일 + 표에 적힌 기간(종목별 실제 값). 토·일이면 다음 월요일로 보정합니다.
  `예탁일로부터 1년`(우리사주조합)은 상장일 기준이 아니라 날짜를 계산하지 않고 문구만 남깁니다.

  확약 수량은 수요예측 때의 '신청 수량'이라 실제 배정과 다릅니다. 그래서 매각제한(배정) 물량과
  더하지 않고 basis='applied' 로 구분해 표시합니다(이중계산 방지).

저장
  lockup.json — data.json·market.json 밖의 별도 파일. 수집 실패가 일정·배너·페이지 생성에
  영향을 주지 않고, 실패 시 이전 값을 그대로 둡니다(state: stale).

사용법
  python3 scripts/lockup_calendar.py                 # 38 상세를 읽어 lockup.json 갱신
  python3 scripts/lockup_calendar.py --dry-run
  python3 scripts/lockup_calendar.py --no-fetch      # 저장된 lockup.json 만 요약(테스트/오프라인)

  fetch_ipo_feeds.py --sync-data 로 매일 도는 경로에서는 38 상세 페이지를 이미 읽으므로
  build_lockup(previous, items, ...) 만 호출합니다(중복 수집 없음).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
DETAIL_URL = "http://www.38.co.kr/html/fund/?o=v&no={no}"
WEEKDAY_KO = "일월화수목금토"

# 화면·보관 규칙 — 한 줄로 조정할 수 있게 모아 둡니다.
LOCKUP_WINDOW_WEEKS = 12     # 전체 일정 캘린더 창(그 뒤는 '이후 N건' 접힘)
NUDGE_DAYS = 7               # 오늘 요약 한 줄 띠 노출 기준(D-7)
KEEP_YEARS = 4               # 상장일 + 4년까지 보관(최대주주 ~3년 이벤트 보존)
WEEKEND_SHIFT = True         # 만기가 토·일이면 다음 영업일로 보정

SOURCE = {
    "label": "38커뮤니케이션 종목 상세(공모후 유통가능 물량·수요예측 결과)",
    "url": "http://www.38.co.kr/html/fund/",
}
SPAC_RE = re.compile(r"스팩|리츠|SPAC", re.I)

# 개인 주주 실명은 화면·파일에 남기지 않고 주주군 라벨로만 표기합니다(공개 신고서 내용이지만 노출 회피).
PERSON_RELATIONS = {"최대주주", "등기임원", "미등기임원", "특수관계인", "전 임직원", "임직원",
                    "대표이사", "발행인", "임원", "전임직원"}
KNOWN_GROUPS = {"최대주주등", "벤처금융", "전문투자자", "상장주선인", "우리사주조합", "공모주주",
                "금융투자", "5% 이상 소유주주", "1% 이상 소유주주", "소액주주", "기관투자자"}
RELATION_LABELS = {
    "벤처금융": "벤처금융",
    "전문투자자": "전문투자자",
    "금융투자": "금융투자",
    "상장주선인": "상장주선인",
    "상장주선인 의무인수": "상장주선인",
    "우리사주조합": "우리사주조합",
    "우리사주조합(공모)": "우리사주조합",
}
COMMIT_KEYS = {"15": "d15", "1": "m1", "3": "m3", "6": "m6"}
COMMIT_LABELS = {"d15": "15일", "m1": "1개월", "m3": "3개월", "m6": "6개월"}


# ---------------------------------------------------------------- 숫자·기간
def _num(value) -> int | None:
    """'6,576,527' · '62.05%' · '-'(없음) → 정수. 숫자가 없으면 None(0으로 채우지 않음)."""
    text = str(value if value is not None else "").strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    if not m:
        return None
    return int(float(m.group(0)))


def _pct(value) -> float | None:
    text = str(value if value is not None else "").strip()
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    if not m:
        return None
    return round(float(m.group(1)), 2)


def _rate(shares: int | None, total: int | None) -> float | None:
    if not shares or not total:
        return None
    return round(shares / total * 100, 2)


def normalize_period(text: str) -> dict | None:
    """표의 매각제한기간 표기 → {'label','months'|'days','basis'}.

    '~3년' → 36개월 · '3년' → 36개월 · '~1개월' → 1개월 · '15일' → 15일
    '예탁일로부터 1년' → 12개월 + basis='deposit'(날짜 계산 불가)
    '-'·''·모르는 표기 → None
    """
    label = re.sub(r"\s+", " ", str(text or "")).replace("\xa0", " ").strip()
    if not label or label in ("-", "–", "—"):
        return None
    basis = "listing"
    if "예탁" in label:
        basis = "deposit"
    body = label.lstrip("~≈약 ")
    m = re.search(r"(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})", body)
    if m:
        # '2027.04.13' 처럼 기간 대신 날짜를 적는 표가 있다 — 그 날짜를 그대로 씁니다.
        return {"label": label, "date": f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}",
                "basis": basis}
    years = sum(int(x) for x in re.findall(r"(\d+)\s*년", body))
    months = sum(int(x) for x in re.findall(r"(\d+)\s*개월", body))
    days = sum(int(x) for x in re.findall(r"(\d+)\s*일", body))
    total_months = years * 12 + months
    if total_months:
        return {"label": label, "months": total_months, "basis": basis}
    if days:
        return {"label": label, "days": days, "basis": basis}
    return None


def add_months(base: dt.date, months: int) -> dt.date:
    """달력 기준 개월 더하기 — 그 달에 없는 날(8/31+6개월)은 말일로 맞춥니다."""
    year = base.year + (base.month - 1 + months) // 12
    month = (base.month - 1 + months) % 12 + 1
    day = base.day
    while day > 1:
        try:
            return dt.date(year, month, day)
        except ValueError:
            day -= 1
    return dt.date(year, month, 1)


def shift_date(base: dt.date, spec: dict) -> tuple[dt.date, str]:
    """상장일 + 기간 → 해제일. 만기가 토·일이면 다음 월요일로 보정(note='영업일 보정').

    공휴일은 넣지 않습니다(매년 관리 필요) — 실제 반환일은 예탁원 반환 조회로 보정.
    """
    if not base or not spec:
        return base, ""
    if spec.get("months"):
        out = add_months(base, int(spec["months"]))
    elif spec.get("days"):
        out = base + dt.timedelta(days=int(spec["days"]))
    else:
        return base, ""
    note = ""
    if WEEKEND_SHIFT and out.weekday() >= 5:      # 5=토 6=일
        out += dt.timedelta(days=7 - out.weekday())
        note = "영업일 보정"
    return out, note


def _short(day: dt.date) -> str:
    return f"{day.month}/{day.day}({WEEKDAY_KO[(day.weekday() + 1) % 7]})"


def _iso(day: dt.date | None) -> str | None:
    return day.isoformat() if day else None


# ---------------------------------------------------------------- 표 구조 파싱
class _Grid(HTMLParser):
    """<TABLE> 을 rowspan/colspan 을 반영한 2차원 격자로 만듭니다.

    38 상세 페이지는 엑셀 내보내기 HTML이라 병합 셀이 많고 행마다 칸 수가 다릅니다
    (12칸/11칸/5칸). 그래서 '오른쪽부터 세기'보다 격자로 펼쳐 열을 맞추는 편이 안전합니다.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[list]]] = []   # tables[i][row][cell] = [text, colspan, rowspan]
        self._row: list[list] | None = None
        self._cell: list[str] | None = None
        self._span = (1, 1)

    @staticmethod
    def _spans(attrs) -> tuple[int, int]:
        def pick(name):
            for key, value in attrs:
                if key == name and value:
                    m = re.search(r"\d+", value)
                    if m:
                        return max(1, int(m.group(0)))
            return 1
        return pick("colspan"), pick("rowspan")

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
            self.tables[-1].append(self._row)
        elif tag in ("td", "th"):
            self._cell = []
            self._span = self._spans(attrs)
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).replace("\xa0", " ").strip()
            self._row.append([text, self._span[0], self._span[1]])
            self._cell = None
        elif tag == "tr":
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def expand_rows(rows: list[list]) -> list[list[str]]:
    """rowspan/colspan 을 펼쳐 모든 행의 길이가 같은 격자로 만듭니다."""
    grid: list[list[str]] = []
    carry: dict[tuple[int, int], str] = {}      # (행, 열) → 위에서 내려온 값
    for r, row in enumerate(rows):
        out: dict[int, str] = {c: t for (rr, c), t in carry.items() if rr == r}
        col = 0
        for cell in row:
            text = cell[0] if isinstance(cell, list) else str(cell)
            colspan = cell[1] if isinstance(cell, list) and len(cell) > 1 else 1
            rowspan = cell[2] if isinstance(cell, list) and len(cell) > 2 else 1
            while col in out:
                col += 1
            for k in range(colspan):
                out[col + k] = text
                for extra in range(1, rowspan):
                    carry[(r + extra, col + k)] = text
            col += colspan
        width = max(out) + 1 if out else 0
        grid.append([out.get(i, "") for i in range(width)])
    width = max((len(r) for r in grid), default=0)
    return [r + [""] * (width - len(r)) for r in grid]


HEADER_WORDS = ("구분", "주주명", "성명", "매각제한", "유통가능", "공모전", "공모후",
                "주식수", "지분율", "기간", "관계", "신청수량")


def _header_rows(grid: list[list[str]]) -> int:
    """머리글 행의 마지막 인덱스(없으면 -1). 데이터 행은 숫자(1,234)나 기간 토큰을 갖습니다."""
    end = -1
    for i, row in enumerate(grid[:6]):
        joined = " ".join(row)
        looks_header = (any(w in joined for w in HEADER_WORDS)
                        and not re.search(r"\d{1,3}(?:,\d{3})+", joined))
        if looks_header:
            end = i
        elif end >= 0:
            break
    return end


def _columns(grid: list[list[str]], end: int) -> dict[str, int]:
    """머리글을 열별로 합쳐('공모전'+'보유주식'+'주식수') 의미별 열 번호를 찾습니다."""
    heads = []
    width = max((len(r) for r in grid), default=0)
    for c in range(width):
        parts = []
        for r in range(end + 1):
            text = grid[r][c] if c < len(grid[r]) else ""
            if text and text not in parts:
                parts.append(text)
        heads.append(" ".join(parts).replace(" ", ""))     # '공모 후'·'공모후' 를 같이 보기

    def find(*words, exclude=()):
        words = [w.replace(" ", "") for w in words]
        excludes = [x.replace(" ", "") for x in exclude]
        for c, head in enumerate(heads):
            if all(w in head for w in words) and not any(x in head for x in excludes):
                return c
        return None

    return {
        "group": find("구분"),
        "name": find("주주명") if find("주주명") is not None else find("성명"),
        "relation": find("관계"),
        "post": find("공모후"),
        "restricted": find("매각제한", exclude=("기간",)),
        "floatable": find("유통가능", exclude=("기간",)),
        "period": find("기간"),
    }


def _cell(row: list[str], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx]


def _group_label(group: str, relation: str, name: str = "") -> tuple[str, bool]:
    """→ (화면에 쓸 주주군 라벨, 실명을 남겨도 되는가)."""
    group = re.sub(r"\s+", " ", group or "").strip()
    relation = re.sub(r"\s+", " ", relation or "").strip()
    if "우리사주" in group or "우리사주" in name:
        return "우리사주조합", True
    if "상장주선인" in group or "상장주선인" in name:
        return "상장주선인", True
    if relation in RELATION_LABELS:
        return RELATION_LABELS[relation], True
    if relation in PERSON_RELATIONS:
        return "최대주주등", False
    for key in ("최대주주", "벤처금융", "전문투자자", "상장주선인", "우리사주", "공모"):
        if key in group or key in relation:
            return ("최대주주등" if key == "최대주주" else
                    "우리사주조합" if key == "우리사주" else key), key != "최대주주"
    return "기타", False


def parse_lockup_tables(html: str) -> dict:
    """38 종목 상세 HTML → 보호예수 표 값.

    반환 키: state, listingDate, totalShares, restrictedShares, floatableShares,
             restrictedRate, floatableRate, commitRate, competition, holders, commitments
    실패해도 예외를 올리지 않고 state='pending'/'partial' 로 돌려줍니다.
    """
    out: dict = {"state": "pending", "holders": [], "commitments": [],
                 "totalShares": None, "restrictedShares": None, "floatableShares": None,
                 "restrictedRate": None, "floatableRate": None,
                 "commitRate": None, "competition": None, "listingDate": None}
    try:
        parser = _Grid()
        parser.feed(html)
        tables = [expand_rows(t) for t in parser.tables]
    except Exception:  # noqa: BLE001 — 깨진 HTML 이 일정 수집을 막지 않게
        return out

    text = re.sub(r"<[^>]+>", " ", html.replace("\xa0", " ")).replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"(?:신규\s*상장일|상장일)\s+(\d{4})\.(\d{2})\.(\d{2})", text)
    if m:
        out["listingDate"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    # ── 수요예측: 기관경쟁률·의무보유확약·기간별 확약 신청수량
    for grid in tables:
        for row in grid:
            for i, cell in enumerate(row):
                if cell == "의무보유확약" and out["commitRate"] is None:
                    for nxt in row[i + 1:]:
                        if nxt:
                            out["commitRate"] = _pct(nxt)
                            break
                if cell == "기관경쟁률" and out["competition"] is None:
                    for nxt in row[i + 1:]:
                        if re.search(r"\d", nxt) and (":1" in nxt or "대 1" in nxt or re.fullmatch(r"[\d.,]+\s*:", nxt)):
                            out["competition"] = nxt
                            break
                key = _commit_key(cell)
                if key:
                    shares = None
                    for nxt in row[i + 1:]:
                        if re.search(r"\d{1,3}(?:,\d{3})+|\b0\b", nxt):
                            shares = _num(nxt)
                            break
                    if shares is not None and all(c["key"] != key for c in out["commitments"]):
                        out["commitments"].append({
                            "key": key, "label": COMMIT_LABELS.get(key, cell), "shares": shares,
                            "date": None, "dateNote": "",
                        })

    # ── 4.공모후 유통가능 물량 표
    lockup_grid = None
    for grid in tables:
        if not grid:
            continue
        end = _header_rows(grid)
        cols = _columns(grid, end)
        if cols["restricted"] is None or cols["period"] is None:
            continue
        if all(_num(_cell(row, cols["restricted"])) is None for row in grid[end + 1:] if row):
            continue
        lockup_grid = (grid, end, cols)
        break

    if lockup_grid is None:
        out["commitments"].sort(key=lambda c: ({"d15": 0, "m1": 1, "m3": 2, "m6": 3}.get(c["key"], 9)))
        out["state"] = "none" if SPAC_RE.search(_page_name(html) or "") else "pending"
        return out

    grid, end, cols = lockup_grid
    last_name = ""
    last_spec: dict | None = None
    block: list[dict] = []
    holders: list[dict] = []
    for row in grid[end + 1:]:
        group = _cell(row, cols["group"])
        name = _cell(row, cols["name"])
        relation = _cell(row, cols["relation"])
        if not any((group, name, relation)):
            continue
        head = f"{group} {name}".strip()
        flat = head.replace(" ", "")
        # '공모 후 합계'·'총계'처럼 주주군 이름 없이 합계만 있는 행 → 표 전체 합계
        is_total = "총계" in flat or ("합계" in flat and "소계" not in flat)
        is_subtotal = not is_total and "소계" in flat
        if is_total:
            out["totalShares"] = _num(_cell(row, cols["post"])) or out["totalShares"]
            out["restrictedShares"] = _num(_cell(row, cols["restricted"])) or out["restrictedShares"]
            out["floatableShares"] = _num(_cell(row, cols["floatable"])) or out["floatableShares"]
            continue
        if is_subtotal:
            # 주주군 소계로 그 블록의 행 합계를 검증·보정합니다(같은 주주가 관계만 바꿔 두 번
            # 적혔거나, 기간이 여러 개인 소액주주 합계 행이 반복되는 표가 있습니다).
            holders.extend(reconcile_block(block, _num(_cell(row, cols["restricted"]))))
            block = []
            continue
        if not name or name in ("-",):
            name = last_name
        else:
            last_name = name
        shares = _num(_cell(row, cols["restricted"]))
        if not shares:
            continue
        spec = normalize_period(_cell(row, cols["period"]))
        if not spec:
            if "우리사주" in f"{group}{name}":
                # 우리사주조합은 상장일이 아니라 예탁일 기준 — 표에 기간이 비어 있으면 날짜 없이 남깁니다.
                spec = {"label": "예탁일 기준", "basis": "deposit"}
            elif not _cell(row, cols["period"]).strip() and last_spec and name == last_name:
                # 같은 주주의 둘째 줄처럼 기간 칸을 비워 두는 표가 있다 — 앞 행의 기간을 이어받습니다.
                spec = dict(last_spec)
            else:
                continue
        last_spec = spec
        label, keep_name = _group_label(group, relation, name)
        block.append({
            "group": label,
            "name": name if keep_name else None,
            "relation": relation or None,
            "shares": shares,
            "rate": _pct(_cell(row, cols["restricted"] + 1)) if cols["restricted"] is not None else None,
            "periodLabel": spec["label"],
            "months": spec.get("months"),
            "days": spec.get("days"),
            "date": spec.get("date"),
            "basis": spec.get("basis", "listing"),
            "dateNote": "",
            "_raw": name,
        })
    holders.extend(reconcile_block(block, None))
    if out["restrictedShares"]:
        holders = reconcile_global(holders, out["restrictedShares"])
    out["holders"] = holders
    out["unconfirmedShares"] = max(0, (out["restrictedShares"] or 0) - sum(h["shares"] for h in holders))

    out["restrictedRate"] = _rate(out["restrictedShares"], out["totalShares"])
    out["floatableRate"] = _rate(out["floatableShares"], out["totalShares"])
    out["holders"] = merge_holders(out["holders"])
    for holder in out["holders"]:
        # 비율은 반올림값을 더하지 않고 수량÷총계로 다시 계산합니다(합계가 어긋나지 않게).
        holder["rate"] = _rate(holder["shares"], out["totalShares"])
    out["commitments"].sort(key=lambda c: ({"d15": 0, "m1": 1, "m3": 2, "m6": 3}.get(c["key"], 9)))
    out["state"] = "ok" if out["totalShares"] else "partial"
    return out


def reconcile_block(rows: list[dict], subtotal: int | None) -> list[dict]:
    """주주군 소계에 맞춰 중복 행을 덜어냅니다.

    같은 이름·수량 행이 두 번 나오는 표(관계만 다른 경우, 기간별로 반복되는 합계 행)는
    행 합계가 소계를 넘습니다. 넘는 만큼만 뒤쪽 중복을 빼고, 모자라거나 소계가 없으면 그대로 둡니다.
    """
    rows = list(rows)
    if subtotal is None:
        return rows
    total = sum(r["shares"] for r in rows)
    while total > subtotal:
        counts: dict[tuple, int] = {}
        for r in rows:
            counts[(r.get("_raw"), r["shares"])] = counts.get((r.get("_raw"), r["shares"]), 0) + 1
        dup_idx = [i for i, r in enumerate(rows) if counts[(r.get("_raw"), r["shares"])] > 1]
        if not dup_idx:
            # 이름만 다른 같은 수량 행(주관사 의무인수·신탁업자 등)도 한 번만 셉니다.
            shares_count: dict[int, int] = {}
            for r in rows:
                shares_count[r["shares"]] = shares_count.get(r["shares"], 0) + 1
            dup_idx = [i for i, r in enumerate(rows) if shares_count[r["shares"]] > 1]
        if not dup_idx:
            break
        idx = dup_idx[-1]
        total -= rows[idx]["shares"]
        rows.pop(idx)
    return rows


def reconcile_global(rows: list[dict], total_shares: int) -> list[dict]:
    """표 전체 합계와 맞추기 — 주주군 소계가 없는 표에서 넘친 행을 덜어냅니다.

    같은 수량이 여러 번 적힌 행(신탁업자 지분을 증권사 이름으로 한 번 더 적은 경우 등)을
    뒤에서부터 빼고, 그래도 넘치면 합계를 넘긴 수량과 같은 행을 찾아 빼는 정도만 합니다.
    모자란 쪽(기간을 못 읽은 행)은 건드리지 않고 unconfirmedShares 로 남깁니다.
    """
    rows = list(rows)
    total = sum(r["shares"] for r in rows)
    while total > total_shares:
        shares_count: dict[int, int] = {}
        for r in rows:
            shares_count[r["shares"]] = shares_count.get(r["shares"], 0) + 1
        dup = [i for i, r in enumerate(rows) if shares_count[r["shares"]] > 1]
        idx = dup[-1] if dup else None
        if idx is None:
            over = total - total_shares
            match = [i for i, r in enumerate(rows) if r["shares"] == over]
            idx = match[-1] if match else None
        if idx is None:
            break
        total -= rows[idx]["shares"]
        rows.pop(idx)
    return rows


def _page_name(html: str) -> str:
    m = re.search(r"<title>\s*IPO공모\s*>\s*([^<]+?)\s*(?:공모주청약|공모주)", html)
    return m.group(1).strip() if m else ""


def _commit_key(text: str) -> str | None:
    """'6 개월 확약' · '15일 확약' → d15/m1/m3/m6. 합계 행은 제외."""
    body = re.sub(r"\s+", "", text or "")
    m = re.fullmatch(r"(\d{1,2})(일|개월)확약", body)
    if not m:
        return None
    num = m.group(1)
    if m.group(2) == "개월" and num in COMMIT_KEYS:
        return COMMIT_KEYS[num]
    if m.group(2) == "일" and num == "15":
        return "d15"
    return None


def merge_holders(holders: list[dict]) -> list[dict]:
    """같은 주주군·이름·기간·기준의 행을 합산해 한 줄로 묶습니다(같은 날짜 = 한 줄)."""
    merged: dict[tuple, dict] = {}
    for h in holders:
        h = {k: v for k, v in h.items() if not k.startswith("_")}
        key = (h["group"], h["name"] or "", h["periodLabel"], h["basis"])
        cur = merged.get(key)
        if cur is None:
            merged[key] = dict(h)
            continue
        cur["shares"] += h["shares"]
        if h.get("rate") is not None and cur.get("rate") is not None:
            cur["rate"] = round(cur["rate"] + h["rate"], 2)
    out = list(merged.values())
    order = {"최대주주등": 0, "벤처금융": 1, "전문투자자": 2, "상장주선인": 3,
             "우리사주조합": 4, "기타": 8}
    out.sort(key=lambda h: (order.get(h["group"], 5), -(h.get("months") or 0), -(h.get("days") or 0),
                            h.get("name") or ""))
    return out


# ---------------------------------------------------------------- 이벤트·캘린더
def build_events(stock: dict) -> list[dict]:
    """holders·commitments → 날짜 오름차순 이벤트.

    · 상장일이 없으면(null) 어떤 날짜도 만들지 않습니다(추정 금지).
    · basis='deposit'(예탁일 기준)은 날짜를 만들지 않고 holders 에만 남깁니다.
    · 확약은 basis='applied'(신청 수량) — 매각제한 물량과 합산하지 않습니다.
    """
    listing = _parse_day(stock.get("listingDate"))
    events: list[dict] = []
    if listing and stock.get("floatableShares"):
        events.append({
            "date": listing.isoformat(),
            "kind": "float",
            "label": "상장일 유통가능",
            "shares": stock["floatableShares"],
            "rate": stock.get("floatableRate"),
            "basis": "table",
            "dateNote": "",
            "period": None,
        })
    if listing:
        grouped: dict[tuple, dict] = {}
        for h in stock.get("holders") or []:
            if h.get("basis") != "listing":
                continue
            if h.get("date"):
                day, note, raw = _parse_day(h["date"]), "", _parse_day(h["date"])
            elif h.get("months") or h.get("days"):
                day, note = shift_date(listing, {"months": h.get("months"), "days": h.get("days")})
                raw = add_months(listing, h["months"]) if h.get("months") else listing + dt.timedelta(days=h["days"])
            else:
                continue
            if not day:
                continue
            key = (day.isoformat(), h["group"])
            if key not in grouped:
                grouped[key] = {
                    "date": day.isoformat(),
                    "kind": "holder",
                    "label": f"{h['group']} {_period_text(h)}",
                    "shares": 0,
                    "rate": None,
                    "basis": "table",
                    "dateNote": (f"만기 {_short(raw)} → 영업일 보정" if note else ""),
                    "period": h["periodLabel"],
                }
            ev = grouped[key]
            ev["shares"] += h["shares"]
            if h.get("rate") is not None:
                ev["rate"] = round((ev["rate"] or 0.0) + h["rate"], 2)
        events.extend(grouped.values())
        for c in stock.get("commitments") or []:
            if not c.get("shares"):
                continue
            spec = _commit_spec(c["key"])
            day, note = shift_date(listing, spec)
            raw = listing + dt.timedelta(days=spec["days"]) if spec.get("days") else add_months(listing, spec["months"])
            events.append({
                "date": day.isoformat(),
                "kind": "commit",
                "label": f"기관 {COMMIT_LABELS.get(c['key'], c.get('label', ''))} 확약",
                "shares": c["shares"],
                "rate": None,
                "basis": "applied",
                "dateNote": (f"만기 {_short(raw)} → 영업일 보정" if note else ""),
                "period": COMMIT_LABELS.get(c["key"], c.get("label", "")),
            })
    events.sort(key=lambda e: (e["date"], 0 if e["kind"] == "float" else 1 if e["kind"] == "holder" else 2))
    return events


def _commit_spec(key: str) -> dict:
    return {"d15": {"days": 15}, "m1": {"months": 1}, "m3": {"months": 3}, "m6": {"months": 6}}.get(key, {})


def _period_text(holder: dict) -> str:
    """화면에 쓰는 기간 표기 — '2년 6개월'·'~1개월'을 짧게 정리합니다."""
    months = holder.get("months")
    if months:
        if months % 12 == 0:
            return f"{months // 12}년"
        return f"{months // 12}년 {months % 12}개월" if months > 12 else f"{months}개월"
    if holder.get("days"):
        return f"{holder['days']}일"
    return str(holder.get("periodLabel") or "").lstrip("~≈약 ")


def _parse_day(value) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def build_calendar(stocks: dict, today: dt.date) -> list[dict]:
    """모든 종목의 ‘오늘 이후’ 이벤트를 날짜 오름차순으로 평탄화하고 D-day 를 붙입니다.

    지난 이벤트(이미 지난 상장일 유통가능 등)는 캘린더에서 빼고 종목 이력(events)에만 둡니다.
    """
    rows: list[dict] = []
    for name, stock in stocks.items():
        for ev in stock.get("events") or []:
            day = _parse_day(ev.get("date"))
            if not day or day < today:
                continue
            rows.append({**ev, "name": name, "slug": stock.get("slug"),
                         "dday": (day - today).days})
    rows.sort(key=lambda r: (r["date"], r["name"]))
    return rows


# ---------------------------------------------------------------- 병합·저장
def merge_stocks(previous: dict, fresh: dict, today: dt.date) -> tuple[dict, bool]:
    """이전 lockup.json 의 stocks 와 이번 수집값을 종목명 기준으로 병합합니다.

    · 새 값이 비었거나(state pending/partial/none) 이전 값이 ok 면 이전 값을 유지합니다
      — 표가 일시적으로 비는 사고로 날짜가 사라지지 않게. 이때 stale=True.
    · 상장일 + KEEP_YEARS 가 지난 종목은 정리합니다(최대주주 ~3년 이벤트가 끝난 뒤).
    """
    before = dict(previous or {})
    merged: dict[str, dict] = {}
    for name in set(before) | set(fresh):
        old = before.get(name)
        new = fresh.get(name)
        if new is None:
            kept = dict(old)
            listing = _parse_day(kept.get("listingDate"))
            if listing and listing + dt.timedelta(days=365 * KEEP_YEARS) < today:
                continue
            merged[name] = kept
            continue
        if old and old.get("state") == "ok" and new.get("state") != "ok":
            keep = dict(old)
            keep["stale"] = True
            merged[name] = keep
            continue
        if old and _same_stock(old, new):
            merged[name] = old          # fetchedAt 만 다른 경우 — 파일을 바꾸지 않습니다(커밋 노이즈 방지)
            continue
        merged[name] = new
    changed = json.dumps(before, sort_keys=True, ensure_ascii=False) != json.dumps(
        merged, sort_keys=True, ensure_ascii=False)
    return merged, changed


def _same_stock(old: dict, new: dict) -> bool:
    """fetchedAt 만 다르고 내용이 같은지 — 매일 같은 값을 다시 커밋하지 않게."""
    a = {k: v for k, v in old.items() if k != "fetchedAt"}
    b = {k: v for k, v in new.items() if k != "fetchedAt"}
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def write_lockup(path: str | Path, payload: dict) -> bool:
    """내용이 바뀐 경우에만 원자적으로 씁니다(바뀌면 True).

    기계가 읽는 파일이라 들여쓰기 없이 씁니다(들여쓰기 1칸이면 1.5배가 됩니다).
    """
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    path = Path(path)
    old = None
    if path.exists():
        try:
            old = path.read_text(encoding="utf-8")
        except OSError:
            old = None
    if old == body:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".lockup-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(body)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def load_previous(path: str | Path) -> dict:
    try:
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- 수집
def build_stock(name: str, parsed: dict, info: dict, today: dt.date, slug: str | None) -> dict:
    """parse_detail 결과 + parse_lockup_tables 결과 + 상장일 힌트 → lockup.json 종목 한 건."""
    table = parsed or {}
    state = table.get("state", "pending")
    listing = (info.get("listingDate") or table.get("listingDate") or None)
    stock = {
        "slug": slug,
        "listingDate": listing,
        "market": info.get("market") or None,
        "totalShares": table.get("totalShares"),
        "restrictedShares": table.get("restrictedShares"),
        "restrictedRate": table.get("restrictedRate"),
        "floatableShares": table.get("floatableShares"),
        "floatableRate": table.get("floatableRate"),
        "commitRate": table.get("commitRate"),
        "competition": table.get("competition"),
        "unconfirmedShares": table.get("unconfirmedShares") or None,
        "state": state,
        "stale": False,
        "fetchedAt": info.get("fetchedAt"),
        "holders": table.get("holders") or [],
        "commitments": table.get("commitments") or [],
    }
    stock["events"] = build_events(stock)          # 상장일이 없으면 [](추정 금지)
    stock["eventCount"] = len(stock["events"])
    stock["holders"] = [
        {k: v for k, v in h.items()
         if not k.startswith("_") and v not in (None, "") and k != "relation"}
        for h in stock["holders"]]
    return stock


def build_lockup(previous: dict, items: list[dict], today: dt.date, now: dt.datetime,
                 detail_fn, slug_map: dict[str, str] | None = None) -> tuple[dict, bool, list[str]]:
    """items(종목명·상장일 힌트)를 상세 페이지로 채워 lockup.json 페이로드를 만듭니다.

    detail_fn(no) -> (parsed_detail, parsed_lockup) 를 호출합니다(같은 HTML 재사용).
    반환: (payload, 바뀌었는지, 로그 줄)
    """
    prev_stocks = previous.get("stocks") or {}
    fresh: dict[str, dict] = {}
    notes: list[str] = []
    slug_map = slug_map or {}
    for item in items:
        name = item.get("name")
        if not name:
            continue
        parsed, table = detail_fn(item.get("no") or "")
        info = dict(item)
        info.setdefault("fetchedAt", now.isoformat(timespec="seconds"))
        stock = build_stock(name, table, info, today, item.get("slug") or slug_map.get(name))
        fresh[name] = stock
        prev = prev_stocks.get(name) or {}
        if stock["state"] != prev.get("state"):
            notes.append(f"보호예수 {name}: {prev.get('state', '없음')} → {stock['state']}")
        if stock["state"] == "ok" and not stock["events"] and not stock.get("listingDate"):
            notes.append(f"보호예수 {name}: 매각제한 표는 확인, 상장일 미확정 → 해제일은 나중에 계산")

    stocks, changed = merge_stocks(prev_stocks, fresh, today)
    for name, stock in stocks.items():
        stock["events"] = build_events(stock) if stock.get("state") == "ok" else (stock.get("events") or [])
        stock["eventCount"] = len(stock.get("events") or [])

    calendar = build_calendar(stocks, today)
    stale = any(s.get("stale") for s in stocks.values())
    payload = {
        "asOf": today.isoformat(),
        "updatedAt": now.isoformat(timespec="seconds"),
        "source": SOURCE,
        "windowWeeks": LOCKUP_WINDOW_WEEKS,
        "nudgeDays": NUDGE_DAYS,
        "stocks": dict(sorted(stocks.items())),
        "calendar": calendar,
        "stale": stale,
    }
    # 종목·일정이 같으면 updatedAt 도 지난 값을 그대로 둡니다(파일이 바뀌지 않아 커밋도 없음).
    body = {k: v for k, v in payload.items() if k not in ("updatedAt", "asOf")}
    prev_body = {k: v for k, v in (previous or {}).items() if k not in ("updatedAt", "asOf")}
    if prev_body and json.dumps(body, sort_keys=True, ensure_ascii=False) == json.dumps(
            prev_body, sort_keys=True, ensure_ascii=False):
        payload["updatedAt"] = (previous or {}).get("updatedAt") or payload["updatedAt"]
        payload["asOf"] = (previous or {}).get("asOf") or payload["asOf"]
        changed = False
    else:
        changed = True
    return payload, changed, notes


# ---------------------------------------------------------------- 단독 실행
def http(url: str, timeout: int = 20, tries: int = 2) -> bytes:
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < tries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"요청 실패: {url} ({last})")


def decode_kr(raw: bytes) -> str:
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def data_items(data: dict, link_nos: dict[str, str], previous: dict,
               extra: list[dict] | None = None) -> list[dict]:
    """data.json 의 추적 종목 + 이전 lockup 종목 + 최근 상장 표 → 수집 항목.

    extra 는 38 신규상장 표(?o=nw)의 최근 상장 종목입니다 — 이미 상장했지만 보호예수가
    남아 있어, 캘린더에 해제 일정이 실제로 있는 쪽은 이 종목들입니다.
    """
    ipo = (data or {}).get("ipo") or {}
    up = ipo.get("upcoming") if isinstance(ipo.get("upcoming"), dict) else {}
    hints: dict[str, dict] = {}

    def add(name, listing=None, market=None):
        name = str(name or "").strip()
        if not name:
            return
        row = hints.setdefault(name, {"name": name})
        if listing and not row.get("listingDate"):
            row["listingDate"] = listing
        if market and not row.get("market"):
            row["market"] = market

    for it in up.get("subscribe") or []:
        add(it.get("name"), it.get("listingDate") or it.get("listing"), it.get("market"))
    for it in up.get("listing") or []:
        add(it.get("name"), it.get("date"), it.get("market"))
    if isinstance(ipo.get("listing"), dict) and ipo["listing"].get("hasListing"):
        add(ipo["listing"].get("name"), ipo["listing"].get("date"), ipo["listing"].get("market"))
    if isinstance(ipo.get("next"), dict):
        add(ipo["next"].get("name"), ipo["next"].get("listingDate"))
    if isinstance(ipo.get("nextListing"), dict):
        add(ipo["nextListing"].get("name"), ipo["nextListing"].get("period"))
    for name, stock in (previous.get("stocks") or {}).items():
        add(name, stock.get("listingDate"), stock.get("market"))
    for it in extra or []:
        add(it.get("name"), it.get("listingDate") or it.get("date"), it.get("market"))

    slug_map = {}
    slugs_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ipo", "slugs.json")
    try:
        with open(slugs_path, encoding="utf-8") as fp:
            slug_map = json.load(fp)
    except (OSError, ValueError):
        slug_map = {}

    cancelled = {c.get("name") for c in ipo.get("cancelled") or [] if c.get("name")}
    items = []
    for name, row in hints.items():
        if name in cancelled:
            continue
        row["no"] = link_nos.get(name, "")
        row["slug"] = slug_map.get(name) or (previous.get("stocks", {}).get(name) or {}).get("slug")
        items.append(row)
    items.sort(key=lambda r: (r.get("listingDate") or "9999", r["name"]))
    return items


def main(argv: list[str] | None = None) -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(here, "data.json"))
    ap.add_argument("--out", default=os.path.join(here, "lockup.json"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-fetch", action="store_true", help="38 호출 없이 저장된 lockup.json 만 요약")
    args = ap.parse_args(argv)

    now = dt.datetime.now(KST)
    previous = load_previous(args.out)
    if args.no_fetch:
        print(json.dumps(summary(previous), ensure_ascii=False, indent=2))
        return 0

    try:
        with open(args.data, encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, ValueError) as exc:
        print(f"data.json 을 읽지 못했습니다: {exc}", file=sys.stderr)
        data = {}

    # 청약일정·신규상장 표에서 종목명→상세번호를 모읍니다(상장 전 종목도 잡히게).
    # 최근 상장 종목은 캘린더에 해제 일정이 실제로 있는 쪽이라 함께 담습니다.
    recent: list[dict] = []
    try:
        from fetch_ipo_feeds import (detail_nos, decode_kr as decode, http as fetch,
                                     parse_new_listings, SCHEDULE_URL, NEW_LISTING_URL)
        link_nos: dict[str, str] = {}
        for url in (NEW_LISTING_URL, SCHEDULE_URL):
            try:
                raw = fetch(url)
                if url == NEW_LISTING_URL:
                    recent = parse_new_listings(decode(raw))
                for name, no in detail_nos(decode(raw)).items():
                    link_nos.setdefault(name, no)
            except Exception as exc:  # noqa: BLE001
                print(f"  ! 상세 번호 수집 실패({url}): {exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"fetch_ipo_feeds 를 불러오지 못했습니다: {exc}", file=sys.stderr)
        link_nos = {}

    from fetch_ipo_feeds import DETAIL_URL as DURL, parse_detail

    cache: dict[str, str] = {}

    def detail_fn(no: str):
        if not no:
            return {}, {"state": "pending"}
        if no not in cache:
            cache[no] = decode_kr(http(DURL.format(no=no)))
            time.sleep(0.4)
        html = cache[no]
        return parse_detail(html), parse_lockup_tables(html)

    items = data_items(data, link_nos, previous, extra=recent)
    print(f"  · 보호예수 수집 대상 {len(items)}종목")
    payload, changed, notes = build_lockup(previous, items, now.date(), now, detail_fn)
    for note in notes:
        print(f"  {note}")
    if not changed:
        print("lockup.json 바뀐 내용 없음 — 쓰지 않습니다.")
        return 0
    if args.dry_run:
        print("--dry-run: lockup.json 을 쓰지 않았습니다.")
        print(json.dumps(summary(payload), ensure_ascii=False, indent=2))
        return 0
    write_lockup(args.out, payload)
    print(f"저장: {args.out}")
    print(json.dumps(summary(payload), ensure_ascii=False, indent=2))
    return 0


def summary(payload: dict) -> dict:
    stocks = (payload or {}).get("stocks") or {}
    states: dict[str, int] = {}
    for s in stocks.values():
        states[s.get("state", "?")] = states.get(s.get("state", "?"), 0) + 1
    nxt = sorted((c for c in (payload or {}).get("calendar") or []),
                 key=lambda c: c["date"])[:5]
    return {
        "asOf": (payload or {}).get("asOf"),
        "stocks": len(stocks),
        "states": states,
        "events": len((payload or {}).get("calendar") or []),
        "next": [f"{c['date']} {c['name']} {c['label']}" for c in nxt],
        "stale": (payload or {}).get("stale"),
    }


if __name__ == "__main__":
    sys.exit(main())
