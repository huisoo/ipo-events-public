#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""상장일 시초가·종가 조회기 (네이버 금융 실시간 API, API 키 불필요).

종목코드와 공모가를 받아 네이버 금융 실시간 시세에서 시초가(ov)·현재가(nv)·
고가(hv)·저가(lv)를 읽고, 공모가 대비 등락률을 계산합니다.

  python3 scripts/fetch_listing_price.py 271160 --ipo-price 5700          # JSON 으로만 출력
  python3 scripts/fetch_listing_price.py 271160 --mode open --apply-data  # data.json ipo.listing.openPrice* 갱신
  python3 scripts/fetch_listing_price.py --mode close --apply-data        # 종목코드·공모가를 data.json 에서 읽어 종가 갱신
  python3 scripts/fetch_listing_price.py --mode close --apply-data --banner --pages --if-needed \
      --stamp "$(TZ=Asia/Seoul date +%H:%M)"                              # GitHub Actions(장 마감 뒤) 한 줄 실행

적용 규칙
  · --mode open  → ipo.listing.openPrice / openChange(시초가) + earlyPrice / earlyChange(장 초반 체결가) 갱신
  · --mode close → ipo.listing.closePrice / closeChange 를 종가(또는 현재가)로 갱신하고,
    points 의 시초/종가 줄(첫 줄)을 '종가 …원(+x%) · 시초 …원 대비 …%' 로 바꿉니다.
    - 15:30 전(장중)이면 현재가가 종가는 아니므로 경고를 출력합니다. 마감 뒤(15:40 루틴 등)에만
      close 모드로 적용하는 것을 권합니다.
  · 그 밖의 필드(lockupRate·floatSummary 등)는 절대 건드리지 않습니다.
  · --banner 를 붙이면 적용 뒤 scripts/generate_banner.py 로 banner.png 도 다시 만듭니다.
  · --pages 를 붙이면 적용 뒤 종목별 페이지(ipo/)·sitemap.xml 도 다시 만듭니다.
  · --stamp HH:MM 을 붙이면 **내용이 실제로 바뀐 경우에만** ipo.updatedAt/updatedLabel(과 최상위 updatedLabel)을
    그 시각으로 갱신합니다.
  · --if-needed(Actions용) — 오늘 상장 종목이 없거나, 이미 해당 값이 채워져 있거나, 장 전이라 시세가
    비어 있으면 오류 없이 exit 0 으로 조용히 끝납니다. 지정하지 않으면 같은 상황이 exit 1 입니다.
    (사람이 직접 돌릴 때는 --if-needed 를 빼고 원인을 확인하는 편을 권합니다.)

등락률은 공모가 기준(상장일 기준가 = 공모가)으로 직접 계산합니다. 공모가를 주지 않으면
data.json 의 ipo.listing.ipoPrice('5,700원' 표기도 인식)를 쓰고, 그마저 없으면 네이버의
기준가(sv)를 대신 사용합니다(결과에 basis 로 표시).

시세 출처
  · 1차 — polling.finance.naver.com 실시간(시초가 ov · 현재가 nv · 고저).
  · 폴백 — m.stock.naver.com/api/stock/{code}/basic (현재가만 · 시초가 없음).
    폴링이 막힌 환경에서도 close 모드는 반영되고, open 모드는 시초가가 없어 건너뜁니다.
  · 시세를 아예 못 받으면 --if-needed 실행은 exit 0 으로 조용히 끝납니다(다음 실행에서 재시도).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
REALTIME_URL = "https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{code}"
BASIC_URL = "https://m.stock.naver.com/api/stock/{code}/basic"      # 폴백 — 현재가만(시초가 없음)
BANNER_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generate_banner.py")


def _json_from_url(url: str, timeout: int = 20, headers: dict | None = None) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    text = None
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", "replace")
    return json.loads(text)


def fetch_basic(code: str, timeout: int = 20) -> dict:
    """모바일 시세 폴백 — 현재가(nv)·시장상태만 줍니다(시초가 ov 는 없음)."""
    payload = _json_from_url(BASIC_URL.format(code=code), timeout, {"Accept": "application/json"})
    price = parse_won(payload.get("closePrice"))
    if not price:
        raise ValueError(f"모바일 시세에 현재가가 없습니다: {str(payload)[:200]}")
    return {"cd": code, "nm": (payload.get("stockName") or "").strip(), "nv": price,
            "ms": payload.get("marketStatus") or "",
            "source": "m.stock.naver.com/api/stock/{code}/basic (폴백)"}


def fetch_realtime(code: str, timeout: int = 20, tries: int = 3) -> dict:
    """SERVICE_ITEM:{code} → datas[0] (ov 시초가 · nv 현재가 · hv 고가 · lv 저가 · sv 기준가).

    실시간 폴링이 계속 실패하면 모바일 시세(현재가만)로 한 번 더 시도합니다.
    """
    last: Exception | None = None
    for attempt in range(tries):
        try:
            payload = _json_from_url(REALTIME_URL.format(code=code), timeout,
                                     {"Referer": "https://finance.naver.com"})
            datas = ((payload.get("result") or {}).get("areas") or [{}])[0].get("datas") or []
            if not datas:
                raise ValueError(f"시세 데이터가 비어 있습니다: {str(payload)[:200]}")
            return datas[0]
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < tries - 1:
                time.sleep(1.5 * (attempt + 1))
    # 폴링이 계속 실패하면 모바일 시세(현재가)로 한 번 더 — 종가 모드는 이것만으로도 반영됩니다.
    try:
        return fetch_basic(code, timeout)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"네이버 실시간 시세 요청 실패({code}): {last} / 폴백도 실패: {exc}")


def parse_won(value) -> int | None:
    """'5,700원' · 5700 · '5700' → 5700."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.search(r"\d[\d,]*", str(value))
    return int(m.group(0).replace(",", "")) if m else None


def won(value: int | None) -> str:
    return f"{value:,}원" if value is not None else ""


def pct(price: int | None, base: int | None) -> str:
    """공모가 대비 등락률 '+77.72%' · '-0.53%' · '0.00%' (기준가 없으면 '')."""
    if not price or not base:
        return ""
    v = round((price / base - 1) * 100, 2)
    text = f"{v:+.2f}%"
    if v == int(v):
        text = f"{int(v):+d}%"
    return text


def snapshot(item: dict, ipo_price: int | None) -> dict:
    base = ipo_price or parse_won(item.get("sv"))
    open_p = parse_won(item.get("ov"))
    cur = parse_won(item.get("nv"))
    high = parse_won(item.get("hv"))
    low = parse_won(item.get("lv"))
    return {
        "code": item.get("cd"),
        "name": (item.get("nm") or "").strip(),
        "ipoPrice": won(ipo_price) if ipo_price else "",
        "basis": "data/지정 공모가" if ipo_price else "네이버 기준가(sv)",
        "open": won(open_p),
        "openChange": pct(open_p, base),
        "current": won(cur),
        "currentChange": pct(cur, base),
        "high": won(high),
        "highChange": pct(high, base),
        "low": won(low),
        "lowChange": pct(low, base),
        "marketStatus": item.get("ms", ""),
        "source": item.get("source") or "polling.finance.naver.com SERVICE_ITEM",
    }


def apply_mode(snap: dict, mode: str) -> dict:
    """data.json ipo.listing 에 채울 필드만 뽑습니다."""
    fields: dict = {}
    if mode == "open":
        if snap.get("open"):
            fields["openPrice"] = snap["open"]
            fields["openChange"] = snap["openChange"]
        # 장 초반 흐름: 종가가 아직 없으므로 큰 가격 자리에 쓸 직전 체결가를 함께 남깁니다.
        if snap.get("current"):
            fields["earlyPrice"] = snap["current"]
            fields["earlyChange"] = snap["currentChange"]
    elif mode == "close":
        if snap.get("current"):
            fields["closePrice"] = snap["current"]
            fields["closeChange"] = snap["currentChange"]
    return fields


def pct_between(price, base) -> str:
    """'19,000원' / '20,000원' → '-5.00%' (숫자가 아니면 '')."""
    p, b = parse_won(price), parse_won(base)
    if not p or not b:
        return ""
    return f"{(p / b - 1) * 100:+.2f}%"


def close_point(snap: dict) -> str:
    """종가 줄 — '종가 11,850원(-7.06%) · 시초 13,000원 대비 -8.85%'.

    snap 의 종가 자리는 current(close 모드에서 적용하는 값)이고, 이미 close 로 들어온
    스냅샷도 받습니다.
    """
    close = snap.get("close") or snap.get("current") or ""
    if not close:
        return ""
    change = snap.get("closeChange") or ("" if snap.get("close") else snap.get("currentChange") or "")
    text = f"종가 {close}" + (f"({change})" if change else "")
    opened = snap.get("open") or ""
    if opened:
        open_change = snap.get("openChange") or ""
        text += f" · 시초 {opened}" + (f"({open_change})" if open_change else "")
        diff = pct_between(close, opened)
        if diff:
            text += f" 대비 {diff}"
    return text


def update_points(listing: dict, line: str) -> bool:
    """points 첫 줄을 종가 줄로 바꿉니다 — 이미 종가/시초 줄이 있으면 그 자리에서 교체."""
    points = listing.get("points")
    if not isinstance(points, list):
        points = []
    for i, point in enumerate(points):
        if isinstance(point, str) and (point.startswith("종가 ") or point.startswith("시초 ")):
            if point == line:
                return False
            points[i] = line
            listing["points"] = points
            return True
    points.insert(0, line)
    listing["points"] = points
    return True


def load_data(path: str) -> dict:
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def save_data(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def regenerate_banner() -> bool:
    try:
        proc = subprocess.run([sys.executable, BANNER_SCRIPT], capture_output=True, text=True, timeout=120)
        out = (proc.stdout or "").strip()
        if out:
            print(out)
        if proc.returncode != 0:
            print(f"banner.png 재생성 실패(exit {proc.returncode}): {(proc.stderr or '').strip()}", file=sys.stderr)
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"banner.png 재생성 실패: {exc}", file=sys.stderr)
        return False


def regenerate_pages() -> bool:
    """종목별 페이지(ipo/)·sitemap.xml 재생성 — 상장 카드의 시초가·종가가 페이지에도 반영되게.

    이어서 홈(index.html) 정적 프리렌더도 다시 채웁니다 — 시초가·종가가 홈 상장 카드에
    바로 반영되게(JS 없이 보는 첫 화면도 같은 숫자)."""
    here = os.path.dirname(os.path.dirname(BANNER_SCRIPT))       # 저장소 루트(scripts 의 부모)
    scripts_dir = os.path.dirname(BANNER_SCRIPT)
    try:
        sys.path.insert(0, scripts_dir)
        from generate_ipo_pages import generate

        stats = generate(
            os.path.join(here, "data.json"),
            os.path.join(here, "ipo"),
            os.path.join(here, "sitemap.xml"),
            os.path.join(here, "insights.json"),
        )
        print(f"종목 페이지 재생성: {json.dumps(stats, ensure_ascii=False)}")
    except Exception as exc:  # noqa: BLE001 — 페이지 생성 실패가 가격 반영을 막지 않게
        print(f"종목 페이지 재생성 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False

    # 홈 프리렌더 — 실패해도 가격 반영 자체는 되돌리지 않습니다.
    try:
        from prerender_index import prerender

        home = prerender(here)
        if home.get("changed"):
            print(f"홈 프리렌더: {home.get('date')} 기준 본문 {home.get('chars')}자 · 내부 링크 "
                  f"{home.get('links')}개 (index.html 갱신)")
    except Exception as exc:  # noqa: BLE001
        print(f"홈 프리렌더 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
    return True


def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    now = dt.datetime.now(KST)
    ap = argparse.ArgumentParser(description="상장일 시초가·종가 조회 (네이버 금융 실시간)")
    ap.add_argument("code", nargs="?", default="", help="종목코드 6자리 (없으면 data.json ipo.listing.code 사용)")
    ap.add_argument("--ipo-price", default="", help="공모가('5,700' · '5,700원') — 없으면 data.json 에서 읽음")
    ap.add_argument("--mode", choices=("open", "close"), default="", help="open=시초가, close=종가(현재가)")
    ap.add_argument("--data", default=os.path.join(here, "data.json"))
    ap.add_argument("--apply-data", action="store_true", help="--mode 로 읽은 값을 data.json ipo.listing 에 반영")
    ap.add_argument("--banner", action="store_true", help="--apply-data 성공 뒤 banner.png 재생성")
    ap.add_argument("--pages", action="store_true", help="--apply-data 성공 뒤 종목별 페이지(ipo/)·sitemap.xml 재생성")
    ap.add_argument("--if-needed", action="store_true",
                    help="오늘 상장 종목이 없거나 이미 값이 채워져 있으면 오류 없이 exit 0 (Actions용)")
    ap.add_argument("--stamp", default="", metavar="HH:MM", help="--apply-data 성공 뒤 updatedAt/updatedLabel 갱신")
    args = ap.parse_args()

    data = None
    listing: dict = {}
    if args.apply_data or not args.code or not args.ipo_price:
        try:
            data = load_data(args.data)
        except FileNotFoundError:
            if args.apply_data or not args.code:
                print(f"{args.data} 이(가) 없습니다. 종목코드와 --ipo-price 를 직접 주세요.", file=sys.stderr)
                return 1
        except json.JSONDecodeError as exc:
            print(f"{args.data} JSON 파싱 실패: {exc}", file=sys.stderr)
            return 1
        listing = ((data or {}).get("ipo") or {}).get("listing") or {}

    def skip(message: str) -> int:
        """오늘 상장이 없거나 이미 채워진 경우 — Actions 에서 실패로 보이지 않게 exit 0."""
        if args.if_needed:
            print(message + " — 건너뜀 (exit 0)")
            return 0
        print(message, file=sys.stderr)
        return 1

    # 오늘 상장 종목이 없으면 네이버 시세를 부를 것도 없이 끝냅니다.
    if args.apply_data:
        if data is None:
            print("--apply-data 에 필요한 data.json 을 못 읽었습니다.", file=sys.stderr)
            return 1
        if not listing:
            return skip("data.json 에 ipo.listing 이 비어 있습니다 — 적용할 곳이 없습니다")
        if not listing.get("code"):
            return skip("오늘 상장 종목이 없습니다(ipo.listing.code 없음)")
        if listing.get("date") and str(listing["date"])[:10] != now.date().isoformat():
            return skip(f"오늘 상장 카드가 아닙니다(ipo.listing.date={listing['date']})")

    code = str(args.code or listing.get("code") or "").strip().upper()
    # 신규 상장 코드는 알파벳이 섞입니다(예: 유캐스트 0175C0) — 숫자 6자리로 막지 않습니다.
    if not re.fullmatch(r"[0-9A-Z]{6}", code):
        print("종목코드(6자리)가 필요합니다. 인자로 주거나 data.json ipo.listing.code 에 넣어 주세요.", file=sys.stderr)
        return 1

    ipo_price = parse_won(args.ipo_price) if args.ipo_price else parse_won(listing.get("ipoPrice"))
    if not ipo_price:
        print("공모가를 못 읽었습니다. --ipo-price 를 주면 등락률을 직접 계산합니다.", file=sys.stderr)

    try:
        item = fetch_realtime(code)
    except Exception as exc:  # noqa: BLE001 — Actions 에서 네이버 일시 장에는 실패로 보이지 않게
        if args.if_needed:
            print(f"시세를 못 받았습니다({exc}) — 이번 실행은 건너뜀 (exit 0)")
            return 0
        print(f"시세 조회 실패: {exc}", file=sys.stderr)
        return 1
    snap = snapshot(item, ipo_price)

    warnings: list[str] = []
    if args.mode == "close" and now.weekday() < 5 and now.time() < dt.time(15, 30):
        warnings.append(f"장중({now:%H:%M} KST)이라 current 는 종가가 아닌 최근 체결가입니다 — close 적용은 15:30 뒤를 권합니다.")
    if snap.get("marketStatus") and "OPEN" in str(snap["marketStatus"]).upper():
        warnings.append(f"시장 상태 ms={snap['marketStatus']} — 장중이라 open/close 값이 확정치가 아닐 수 있습니다.")

    fields = apply_mode(snap, args.mode) if args.mode else {}

    if args.apply_data:
        if str(listing["code"]) != code:
            return skip(f"data.json ipo.listing.code({listing['code']})와 요청 코드({code})가 다릅니다")
        if not fields:
            return skip(f"--mode {args.mode} 로 읽은 값이 비어 있습니다(장 전이거나 시세 없음)")
        before = json.dumps(listing, sort_keys=True, ensure_ascii=False)
        listing.update(fields)
        if args.mode == "close":
            line = close_point(snap)
            if line:
                update_points(listing, line)
        changed = json.dumps(listing, sort_keys=True, ensure_ascii=False) != before
        if not changed:
            print(f"이미 반영된 값입니다 — {args.data} 를 바꾸지 않았습니다 (exit 0)")
            return 0
        if args.stamp and re.fullmatch(r"\d{1,2}:\d{2}", args.stamp):
            stamp_iso = f"{now.date().isoformat()}T{int(args.stamp.split(':')[0]):02d}:{args.stamp.split(':')[1]}:00+09:00"
            ipo_block = data.setdefault("ipo", {})
            ipo_block["updatedAt"] = stamp_iso
            ipo_block["updatedLabel"] = args.stamp
            data["updatedLabel"] = args.stamp
        save_data(args.data, data)
        print(f"적용: {args.data} ipo.listing ← {json.dumps(fields, ensure_ascii=False)}")
        if args.banner:
            regenerate_banner()
        if args.pages:
            regenerate_pages()

    report = dict(snap)
    if args.mode:
        report["mode"] = args.mode
    if fields:
        report["applied"] = fields
    report["warnings"] = warnings
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
