#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""공모주 시장 수급 온도계 — market.json 생성기 (API 키 불필요).

무엇으로 만드나
  1) 지수  : 네이버 금융 모바일 시세 `m.stock.naver.com/api/index/{KOSDAQ|KOSPI}/price`
             — 최근 10거래일 종가·전일 등락률. 5거래일 누적 등락률을 직접 계산한다.
  2) 상장 성적 : 38커뮤니케이션 신규상장 표(`?o=nw`)의 시초가·공모가 대비 등락률·첫날 종가.
             표는 최근 20행(≈4주)만 주므로 market.json 에 45일 누적해 둔다.

판정(결정론)
  점수 = 상장신호(시초 승률 ≥0.6 +1 / ≤0.4 −1) + 지수신호(코스닥 5거래일 ≥+2% +1 / ≤−2% −1)
  점수 ≥ +1 따뜻함 · 0 중립 · ≤ −1 차가움. 스팩·리츠는 통계에서 빼고, 대표 수익률은 중앙값.
  문구는 템플릿 고정(생성형 AI 미사용) — 숫자만 인용하므로 틀릴 수 없게.

사용법
  python3 scripts/fetch_market.py              # 38 신규상장 표 + 지수를 받아 market.json 갱신
  python3 scripts/fetch_market.py --dry-run    # 파일을 쓰지 않고 결과만 출력
  python3 scripts/fetch_market.py --no-index   # 지수 호출 없이(테스트/오프라인) 상장 통계만
  python3 scripts/fetch_market.py --no-listings  # 38 표 호출 없이 저장된 상장 이력만

  fetch_ipo_feeds.py --sync-data 로 매일 도는 경로에서는 38 표를 이미 받았으므로
  build_market(previous, nw_listings, now) 만 호출한다(중복 수집 없음).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import statistics
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
INDEX_URL = "https://m.stock.naver.com/api/index/{code}/price?pageSize={count}"
INDEX_NAMES = {"KOSDAQ": "코스닥", "KOSPI": "코스피"}
INDEX_CODES = ("KOSDAQ", "KOSPI")
PRIMARY_DAYS = 14           # 화면 대표 창
FALLBACK_DAYS = 30          # 표본 부족 시
MIN_SAMPLE = 3              # 이보다 적으면 판정에 쓰지 않음
HISTORY_KEEP_DAYS = 45      # market.json 에 남기는 상장 이력
INDEX_HISTORY = 10          # 지수 종가 보관 행 수
PENDING_DAYS = 7            # 시초가 미확인 각주를 남기는 최근 일수
CLOSE_CONFIRM = dt.time(15, 40)   # 이 시각 전이면 당일 행을 장중값으로 보고 버린다
SPAC = re.compile(r"스팩|리츠")
SOURCE = {
    "indices": "네이버 금융 모바일 지수 시세 (m.stock.naver.com)",
    "listings": "38커뮤니케이션 신규상장 일정 (38.co.kr/html/fund/index.htm?o=nw)",
}
TEMP_LINE = {
    "warm": "공모가를 웃도는 상장이 더 많았던 구간이에요.",
    "mid": "공모가 위·아래가 비슷하게 갈린 구간이에요.",
    "cold": "공모가를 밑도는 상장이 더 많았던 구간이에요.",
}


# ── 값 파싱 ────────────────────────────────────────────
def parse_num(value) -> float | None:
    """'4,915.68' · '-15.29%' · '0%' · 17100 → float. '-'·'%'·'예정'·'상장'·'' → None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text in ("", "-", "—", "%", "예정", "상장"):
        return None
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _int(value: float | None) -> int | None:
    return int(round(value)) if value is not None else None


def _round(value: float | None, digits: int = 2) -> float | None:
    return round(value, digits) if value is not None else None


def _date(value) -> dt.date | None:
    """'2026-11-27' · '2026-11-27T...' → date."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(value or ""))
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _change_pct(price, base) -> float | None:
    """공모가 대비 등락률(%). 공모가가 없으면 None."""
    if price is None or not base:
        return None
    return round((price / base - 1) * 100, 2)


# ── 지수 ─────────────────────────────────────────────
def fetch_index_rows(code: str, count: int = INDEX_HISTORY, timeout: int = 20,
                     tries: int = 3) -> list[dict]:
    """[{'date':'2026-11-27','close':708.99,'dayChange':8.13}, ...] 최신순.

    네이버 모바일 지수 시세. 실패는 RuntimeError 로 올린다(호출부가 폴백).
    """
    url = INDEX_URL.format(code=code, count=count)
    last: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            rows: list[dict] = []
            for item in payload if isinstance(payload, list) else []:
                date = str(item.get("localTradedAt") or "")[:10]
                close = parse_num(item.get("closePrice"))
                if not date or close is None:
                    continue
                rows.append({"date": date, "close": close,
                             "dayChange": parse_num(item.get("fluctuationsRatio"))})
            if not rows:
                raise ValueError(f"지수 시세가 비어 있습니다({code})")
            return rows
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < tries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"네이버 지수 시세 요청 실패({code}): {last}")


def index_block(code: str, rows: list[dict], now: dt.datetime) -> dict | None:
    """행 목록 → market.json indices[] 1건.

    · 당일 행이 있고 now < 15:40 이면 그 행은 장중값 → 버린다(직전 거래일 기준).
    · 6행 미만이면 fiveDay=None (5거래일 등락률을 못 만든다).
    """
    usable = sorted(
        (r for r in rows if _date(r.get("date")) and r.get("close") is not None),
        key=lambda r: str(r.get("date")), reverse=True)
    if usable and str(usable[0].get("date"))[:10] == now.date().isoformat() and now.time() < CLOSE_CONFIRM:
        usable = usable[1:]
    if not usable:
        return None
    head = usable[0]
    five = None
    if len(usable) >= 6 and usable[5].get("close"):
        five = round((head["close"] / usable[5]["close"] - 1) * 100, 2)
    return {
        "code": code,
        "name": INDEX_NAMES.get(code, code),
        "asOf": str(head.get("date"))[:10],
        "close": round(float(head["close"]), 2),
        "dayChange": _round(head.get("dayChange")),
        "fiveDay": five,
        "history": [{"date": str(r.get("date"))[:10], "close": round(float(r["close"]), 2)}
                    for r in usable[:INDEX_HISTORY]],
    }


# ── 상장 이력 ─────────────────────────────────────────
def _listing_row(item: dict) -> dict:
    """38 표 1행 → 저장용 행(숫자는 시도 때 숫자일 때만)."""
    name = (item.get("name") or "").strip()
    ipo = _int(parse_num(item.get("ipoPrice")))
    close = _int(parse_num(item.get("close")))
    row = {
        "name": name,
        "date": str(item.get("date") or "")[:10],
        "ipoPrice": ipo,
        "open": _int(parse_num(item.get("open"))),
        "openChange": _round(parse_num(item.get("openChange"))),
        "close": close,
        "closeChange": _change_pct(close, ipo),
        "spac": bool(SPAC.search(name)) or ipo == 2000,
    }
    return row


def merge_listings(previous: list[dict], fresh: list[dict],
                   today: dt.date) -> tuple[list[dict], int]:
    """38 표 → 누적 이력. 반환 (이력, 새로 들어온 건수).

    · 키: (name, date). 기존 행의 숫자 값은 '새 값이 숫자일 때만' 덮어쓴다
      (상장 당일 '-' → 16:13 확정치로 채우되, 파싱 실패로 확정치를 지우지 않는다).
    · HISTORY_KEEP_DAYS 밖·장래 행은 버린다. closeChange 는 여기서 계산해 저장한다.
    """
    cutoff = today - dt.timedelta(days=HISTORY_KEEP_DAYS)
    old: dict[tuple, dict] = {}
    for row in previous or []:
        if row.get("name") and row.get("date"):
            old[(row["name"], str(row["date"])[:10])] = row
    previous_keys = set(old)

    merged: list[dict] = []
    numeric = ("ipoPrice", "open", "openChange", "close")
    for item in fresh or []:
        if not item.get("name") or not _date(item.get("date")):
            continue
        key = (item["name"].strip(), str(item["date"])[:10])
        new_row = _listing_row(item)
        prev_row = old.pop(key, None)
        if prev_row is not None:
            row = dict(prev_row)
            for field in numeric:
                if new_row.get(field) is not None:
                    row[field] = new_row[field]
            row["spac"] = bool(prev_row.get("spac")) or new_row["spac"]
            row["closeChange"] = _change_pct(row.get("close"), row.get("ipoPrice"))
            new_row = row
        merged.append(new_row)

    merged.extend(old.values())

    out: list[dict] = []
    for row in merged:
        d = _date(row.get("date"))
        if not d or d > today or d < cutoff:
            continue
        if not isinstance(row.get("spac"), bool):
            row["spac"] = bool(SPAC.search(str(row.get("name") or "")))
        out.append(row)
    out.sort(key=lambda r: (str(r.get("date")), str(r.get("name"))), reverse=True)
    new_count = sum(1 for row in out
                    if (row.get("name"), str(row.get("date"))[:10]) not in previous_keys)
    return out, new_count


# ── 통계·판정 ─────────────────────────────────────────
def window_stats(listings: list[dict], days: int, today: dt.date) -> dict:
    """§3.1 정의 그대로 — 스팩 제외, 시초 승률·중앙값, 첫날 종가 보조 지표."""
    start = today - dt.timedelta(days=days)
    spac_excluded = 0
    opens: list[float] = []
    closes: list[float] = []
    for row in listings or []:
        d = _date(row.get("date"))
        if not d or d < start or d > today:
            continue
        if row.get("spac"):
            spac_excluded += 1
            continue
        open_change = parse_num(row.get("openChange"))
        if open_change is not None:
            opens.append(open_change)
        close_change = parse_num(row.get("closeChange"))
        if close_change is None:
            close_change = _change_pct(parse_num(row.get("close")), parse_num(row.get("ipoPrice")))
        if close_change is not None:
            closes.append(close_change)

    wins = sum(1 for v in opens if v > 0)
    flat = sum(1 for v in opens if v == 0)
    close_wins = sum(1 for v in closes if v > 0)
    return {
        "days": days,
        "n": len(opens),
        "wins": wins,
        "flat": flat,
        "winRate": _round(wins / len(opens) * 100, 1) if opens else None,
        "medianOpen": _round(statistics.median(opens)) if opens else None,
        "avgOpen": _round(statistics.fmean(opens)) if opens else None,
        "closeN": len(closes),
        "closeWins": close_wins,
        "closeMedian": _round(statistics.median(closes)) if closes else None,
        "spacExcluded": spac_excluded,
    }


def verdict(d14: dict, d30: dict, kosdaq: dict | None) -> tuple[str, str, str, bool]:
    """→ (temperature, basis, line, index_ok). §3.3 점수식 + §7 문장 템플릿."""
    d14 = d14 or {}
    d30 = d30 or {}
    use_primary = (d14.get("n") or 0) >= MIN_SAMPLE
    stats = d14 if use_primary else d30
    basis = "d14" if use_primary else "d30"

    five = kosdaq.get("fiveDay") if isinstance(kosdaq, dict) else None
    index_ok = five is not None

    if (stats.get("n") or 0) < MIN_SAMPLE:
        parts = [] if index_ok else ["지수는 확인하지 못해 상장 성적만 봤어요."]
        parts.append("상장 표본이 아직 적어요.")
        return "mid", basis, " ".join(parts), index_ok

    rate = stats.get("winRate")
    rate = (rate / 100) if isinstance(rate, (int, float)) else 0.5
    score = 0
    if rate >= 0.6:
        score += 1
    elif rate <= 0.4:
        score -= 1
    if five is not None:
        if five >= 2:
            score += 1
        elif five <= -2:
            score -= 1
    temperature = "warm" if score >= 1 else ("cold" if score <= -1 else "mid")

    parts: list[str] = []
    if not index_ok:
        parts.append("지수는 확인하지 못해 상장 성적만 봤어요.")
    if basis == "d30":
        parts.append("상장 표본이 적어 최근 30일 흐름으로 봤어요.")
    parts.append(TEMP_LINE[temperature])
    return temperature, basis, " ".join(parts), index_ok


# ── 조립 ─────────────────────────────────────────────
def _index_with_fallback(code: str, previous: dict, now: dt.datetime,
                         fetch_index) -> dict | None:
    """이번 실행 지수 → 실패하면 저장된 history 로 5거래일 등락률을 다시 계산."""
    block = None
    if fetch_index is not None:
        try:
            block = index_block(code, fetch_index(code), now)
        except Exception as exc:  # noqa: BLE001 — 지수 실패가 상장 통계를 막지 않게
            print(f"  ! 지수({code}) 실패: {exc}", file=sys.stderr)
    if block is not None:
        return block
    for item in previous.get("indices") or []:
        if item.get("code") != code:
            continue
        rows = [{"date": h.get("date"), "close": h.get("close"), "dayChange": None}
                for h in item.get("history") or [] if _date(h.get("date"))]
        block = index_block(code, rows, now)
        if block is not None:
            block["dayChange"] = item.get("dayChange")
        return block
    return None


def build_market(previous: dict, nw_listings: list[dict], now: dt.datetime,
                 *, fetch_index=fetch_index_rows) -> dict:
    """전체 조립. 38 표가 비면 previous['listings'] 를 그대로 쓰고 stale=True."""
    previous = previous or {}
    today = now.date()
    previous_listings = previous.get("listings") or []

    if nw_listings:
        listings, new_count = merge_listings(previous_listings, nw_listings, today)
        stale = False
    else:
        listings, new_count = merge_listings(previous_listings, [], today)
        stale = True

    d14 = window_stats(listings, PRIMARY_DAYS, today)
    d30 = window_stats(listings, FALLBACK_DAYS, today)

    indices: list[dict] = []
    for code in INDEX_CODES:
        block = _index_with_fallback(code, previous, now, fetch_index)
        if block is not None:
            indices.append(block)
    kosdaq = next((b for b in indices if b["code"] == "KOSDAQ"), None)

    if stale and previous.get("stats"):
        # 38 표를 못 읽은 실행 — 판정·통계는 직전 값을 유지하고 지수만 새로 받는다.
        stats = {
            "d14": previous["stats"].get("d14") or d14,
            "d30": previous["stats"].get("d30") or d30,
        }
        basis = previous.get("basis") if previous.get("basis") in stats else (
            "d14" if (stats["d14"].get("n") or 0) >= MIN_SAMPLE else "d30")
        temperature = previous.get("temperature") if previous.get("temperature") in TEMP_LINE else "mid"
        line = previous.get("line") or TEMP_LINE[temperature]
        index_ok = bool(kosdaq and kosdaq.get("fiveDay") is not None)
    else:
        stats = {"d14": d14, "d30": d30}
        temperature, basis, line, index_ok = verdict(d14, d30, kosdaq)

    if stale and previous.get("asOf"):
        as_of = previous["asOf"]
    elif kosdaq:
        as_of = kosdaq["asOf"]
    else:
        dated = [str(r.get("date"))[:10] for r in listings if _date(r.get("date"))]
        as_of = max(dated) if dated else today.isoformat()

    pending = [
        {"name": row.get("name"), "date": str(row.get("date"))[:10]}
        for row in listings
        if not row.get("spac") and parse_num(row.get("openChange")) is None
        and _date(row.get("date")) and today - dt.timedelta(days=PENDING_DAYS) <= _date(row["date"]) <= today
    ]

    return {
        "asOf": as_of,
        "updatedAt": now.isoformat(timespec="seconds"),
        "windowDays": (stats.get(basis) or {}).get("days") or PRIMARY_DAYS,
        "indices": indices,
        "stats": stats,
        "basis": basis,
        "indexOk": index_ok,
        "temperature": temperature,
        "line": line,
        "listings": listings,
        "pending": pending,
        "stale": stale,
        "source": SOURCE,
    }


def write_market(path: str | Path, market: dict) -> bool:
    """내용이 같으면 쓰지 않는다(불필요한 커밋 방지). update_insights 와 같은 tempfile+replace."""
    path = Path(path)
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            same = ({k: v for k, v in current.items() if k != "updatedAt"}
                    == {k: v for k, v in market.items() if k != "updatedAt"})
            if same:
                return False
        except (OSError, ValueError):
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(market, ensure_ascii=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(payload)
            output.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    return True


# ── CLI ──────────────────────────────────────────────
def load_previous(path: str | Path) -> dict:
    try:
        with open(path, encoding="utf-8") as saved:
            data = json.load(saved)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_new_listings(timeout: int = 20, tries: int = 2) -> list[dict]:
    """38커뮤니케이션 신규상장 표. fetch_ipo_feeds 의 파서를 그대로 쓴다(중복 구현 없음)."""
    from fetch_ipo_feeds import NEW_LISTING_URL, decode_kr, http, parse_new_listings

    return parse_new_listings(decode_kr(http(NEW_LISTING_URL, timeout=timeout, tries=tries)))


def summary_lines(market: dict) -> list[str]:
    stats = market["stats"].get(market["basis"]) or {}
    lines = []
    chips = " · ".join(
        f"{ix['name']} {ix['fiveDay']:+.1f}% (5거래일)" if ix.get("fiveDay") is not None
        else f"{ix['name']} 확인 불가"
        for ix in market["indices"]
    )
    if chips:
        lines.append(f"  · 지수: {chips}")
    if stats.get("n"):
        lines.append(
            f"  · 최근 {stats['days']}일 상장 {stats['n']}곳 중 {stats['wins']}곳 시초 상승"
            f" (중앙 {stats['medianOpen']:+.2f}% · 첫날 종가 {stats.get('closeWins', 0)}/"
            f"{stats.get('closeN', 0)})")
    else:
        lines.append("  · 상장 표본 없음")
    lines.append(f"  · 온도: {market['temperature']} ({market['basis']}) — {market['line']}")
    if market.get("pending"):
        lines.append("  · 시초가 확인 전: " + ", ".join(p["name"] for p in market["pending"]))
    if market.get("stale"):
        lines.append("  · 38 표를 못 읽어 저장된 상장 이력을 유지했습니다(stale).")
    return lines


def main(argv: list[str] | None = None) -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="공모주 시장 수급 온도계 → market.json")
    ap.add_argument("--out", default=os.path.join(here, "market.json"))
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 결과만 출력")
    ap.add_argument("--no-index", action="store_true", help="지수 호출 없이 상장 통계만")
    ap.add_argument("--no-listings", action="store_true", help="38 신규상장 표 호출 없이 저장된 이력만")
    args = ap.parse_args(argv)

    now = dt.datetime.now(KST)
    previous = load_previous(args.out)

    nw_listings: list[dict] = []
    if not args.no_listings:
        try:
            nw_listings = load_new_listings()
            print(f"  · 38 신규상장 표: {len(nw_listings)}건")
        except Exception as exc:  # noqa: BLE001 — 표 실패 시 저장된 이력 유지
            print(f"  ! 신규상장 표 실패: {exc}", file=sys.stderr)

    market = build_market(previous, nw_listings, now,
                          fetch_index=None if args.no_index else fetch_index_rows)
    previous_keys = {(r.get("name"), str(r.get("date"))[:10])
                     for r in previous.get("listings") or [] if r.get("name")}
    new_count = sum(1 for r in market["listings"]
                    if (r.get("name"), str(r.get("date"))[:10]) not in previous_keys)
    print(f"시장 온도계 — {now.strftime('%Y-%m-%d %H:%M KST')}")
    for line in summary_lines(market):
        print(line)

    if args.dry_run:
        print("\n--dry-run: 파일을 쓰지 않았습니다.")
        return 0
    if write_market(args.out, market):
        print(f"\n저장: {args.out} (상장 이력 {len(market['listings'])}건 · 새 상장 {new_count}건)")
    else:
        print("\n바뀐 내용 없음 — market.json 을 쓰지 않습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
