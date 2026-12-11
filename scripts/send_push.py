#!/usr/bin/env python3
"""마이돈 공모주 — 웹 푸시 발송기 (GitHub Actions 가 평일 두 번 호출)

  08:40 KST  상장일 아침 알림  → python3 scripts/send_push.py --kind listing
  14:00 KST  청약 마감 리마인드 → python3 scripts/send_push.py --kind closing

data.json 만 읽어 오늘 이벤트를 만들고 Worker `/send` 로 넘깁니다. 누구에게 보낼지는
Worker 가 구독별 설정(prefs)·체크 종목(watched)과 종목 slug 로 정합니다.

  · 종목 slug 는 사이트의 /ipo/{slug}/ 주소와 같은 규칙 — ipo/slugs.json 을 먼저 보고,
    없으면 생성기(scripts/generate_ipo_pages.py)의 slugify 를 그대로 씁니다.
  · 오늘 이벤트가 없으면 요청하지 않고 0건으로 끝납니다(불필요한 호출 없음).
  · --dry-run 은 Worker 에 dryRun 만 보내 실제 발송 없이 대상 수·문구를 확인합니다.

환경 변수
  PUSH_WORKER_URL   예: https://push.mydon.kr
  PUSH_API_KEY      Worker 의 PUSH_API_KEY 와 같은 값(GitHub Secret)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate_ipo_pages import parse_day, slugify  # noqa: E402  (생성기와 같은 날짜·slug 규칙)

KST = dt.timezone(dt.timedelta(hours=9))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def today_kst() -> dt.date:
    return dt.datetime.now(KST).date()


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_slugs(root: str) -> dict:
    path = os.path.join(root, "ipo", "slugs.json")
    try:
        data = load_json(path)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def slug_for(name: str, slugs: dict) -> str:
    key = str(name or "").strip()
    if not key:
        return ""
    if key in slugs:
        return str(slugs[key])
    return slugify(key)


def _clean_price(value) -> str:
    s = str(value or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s[:40]


def _item(entry: dict, slugs: dict) -> dict:
    name = str(entry.get("name") or "").strip()
    return {
        "name": name,
        "slug": slug_for(name, slugs),
        "price": _clean_price(entry.get("price") or entry.get("ipoPrice")),
        "brokers": str(entry.get("brokers") or "").strip()[:80],
    }


def _dedupe(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for it in items:
        key = it.get("slug") or it.get("name")
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def listing_items(data: dict, day: dt.date, slugs: dict) -> list[dict]:
    """그날 상장하는 종목 — 오늘 카드(ipo.listing) + 앞으로의 상장 일정(ipo.upcoming.listing)."""
    ipo = data.get("ipo") or {}
    items: list[dict] = []

    today_listing = ipo.get("listing") or {}
    if today_listing.get("hasListing"):
        listed = parse_day(today_listing.get("date")) or parse_day(ipo.get("date"))
        if listed == day:
            items.append(_item({
                "name": today_listing.get("name"),
                "price": today_listing.get("ipoPrice") or today_listing.get("price"),
                "brokers": today_listing.get("brokers"),
            }, slugs))

    for entry in (ipo.get("upcoming") or {}).get("listing") or []:
        if not isinstance(entry, dict):
            continue
        if parse_day(entry.get("date")) == day:
            items.append(_item(entry, slugs))

    return _dedupe([it for it in items if it["name"]])


def closing_items(data: dict, day: dt.date, slugs: dict) -> list[dict]:
    """그날 청약이 마감되는 종목 — 오늘 청약 카드(ipo.subscribe) + 청약 일정(ipo.upcoming.subscribe).

    마감일은 ipo.subscribe 의 closeDate(있으면) 또는 upcoming 의 end 입니다.
    """
    ipo = data.get("ipo") or {}
    items: list[dict] = []

    for entry in ipo.get("subscribe") or []:
        if not isinstance(entry, dict):
            continue
        end = parse_day(entry.get("closeDate")) or parse_day(entry.get("end"))
        if end == day:
            items.append(_item(entry, slugs))

    for entry in (ipo.get("upcoming") or {}).get("subscribe") or []:
        if not isinstance(entry, dict):
            continue
        if parse_day(entry.get("end")) == day:
            items.append(_item(entry, slugs))

    return _dedupe([it for it in items if it["name"]])


def build_payload(data: dict, kind: str, day: dt.date, slugs: dict) -> dict:
    if kind == "listing":
        items = listing_items(data, day, slugs)
    elif kind == "closing":
        items = closing_items(data, day, slugs)
    else:  # test — 종목 없이 모든 구독에 확인용 1건
        items = []
    return {"kind": kind, "date": day.isoformat(), "items": items}


def post_send(worker_url: str, api_key: str, payload: dict, timeout: int = 20) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        worker_url.rstrip("/") + "/send",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": "Bearer " + api_key,
            "User-Agent": "mydon-ipo-push-sender/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise SystemExit(f"Worker /send 실패: HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise SystemExit(f"Worker 에 연결하지 못했습니다: {e.reason}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="마이돈 공모주 웹 푸시 발송")
    ap.add_argument("--kind", required=True, choices=["listing", "closing", "test"])
    ap.add_argument("--date", default="", help="YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--data", default=os.path.join(HERE, "data.json"))
    ap.add_argument("--slugs", default=os.path.join(HERE, "ipo", "slugs.json"))
    ap.add_argument("--worker", default=os.environ.get("PUSH_WORKER_URL", ""))
    ap.add_argument("--api-key", default=os.environ.get("PUSH_API_KEY", ""))
    ap.add_argument("--dry-run", action="store_true", help="실제 발송 없이 대상 수·문구만 확인")
    ap.add_argument("--print-only", action="store_true", help="Worker 호출 없이 payload 만 출력")
    args = ap.parse_args(argv)

    day = parse_day(args.date) if args.date else today_kst()
    if not day:
        raise SystemExit(f"--date 형식이 잘못됐습니다: {args.date}")

    data = load_json(args.data)
    try:
        slugs = load_json(args.slugs) if args.slugs else {}
    except (OSError, ValueError):
        slugs = {}
    if not isinstance(slugs, dict):
        slugs = {}

    payload = build_payload(data, args.kind, day, slugs)
    if args.dry_run:
        payload["dryRun"] = True

    print(f"[{args.kind}] {day.isoformat()} — 종목 {len(payload['items'])}건")
    for it in payload["items"]:
        print(f"  · {it['name']} ({it['slug']}) {it['price']} {it['brokers']}".rstrip())

    if args.print_only:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not args.kind == "test" and not payload["items"]:
        print("오늘 해당하는 종목이 없어 발송하지 않습니다.")
        return 0

    if not args.worker:
        raise SystemExit("PUSH_WORKER_URL 이 없습니다 — Worker 배포 주소를 환경 변수로 넘겨 주세요.")
    if not args.api_key:
        raise SystemExit("PUSH_API_KEY 가 없습니다 — GitHub Secret 과 같은 값을 넘겨 주세요.")

    result = post_send(args.worker, args.api_key, payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
