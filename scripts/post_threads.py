#!/usr/bin/env python3
"""마이돈 공모주 — 스레드(Threads) 평일 아침 자동 포스팅

  08:30 KST  오늘 청약·상장을 요약해 스레드에 한 건 올립니다.
             (.github/workflows/post-threads.yml — cron '30 23 * * 0-4' UTC = 월~금 08:30 KST)

  data.json(오늘 청약·상장)과 insights.json(오늘 한 줄)만 읽어 **500자 이내** 텍스트를 만들고,
  Threads Graph API 두 단계로 발행합니다.

    POST {base}/{user_id}/threads          media_type=TEXT · text  → container id
    POST {base}/{user_id}/threads_publish  creation_id            → media id

  · 오늘 청약·상장이 0건인 평일이거나 주말이면 발행하지 않습니다(도배 방지, --force 로만 강제).
  · --dry-run 은 네트워크를 전혀 쓰지 않고 만들어진 텍스트·글자 수만 보여줍니다.
  · 토큰은 Worker(PUSH_WORKER_URL)의 D1(threads_config)에서 읽고, 마지막 갱신이 7일 이상
    지났으면 refresh_access_token 으로 갱신해 Worker 에 다시 저장합니다.
  · Worker 토큰이 없으면 환경 변수 THREADS_ACCESS_TOKEN·THREADS_USER_ID 로 대신합니다.
  · 토큰이 하나도 없으면 실패가 아니라 '건너뜀'(exit 0)으로 끝납니다 — 계정·토큰 발급 전에도
    워크플로가 초록으로 돌게 하기 위해서입니다.

환경 변수
  PUSH_WORKER_URL       예: https://push.mydon.kr   (토큰 보관·갱신 Worker)
  PUSH_API_KEY          Worker 의 PUSH_API_KEY 와 같은 값(GitHub Secret)
  THREADS_USER_ID       Worker 에 없을 때 fallback
  THREADS_ACCESS_TOKEN  Worker 에 없을 때 fallback (long-lived · 60일)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate_ipo_pages import parse_day  # noqa: E402  (사이트와 같은 날짜 규칙)

KST = dt.timezone(dt.timedelta(hours=9))
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

API_BASE = "https://graph.threads.net/v1.0"
REFRESH_URL = "https://graph.threads.net/refresh_access_token"

MAX_LEN = 500                      # 스레드 텍스트 상한(이모지는 UTF-8 바이트로 계산)
MIN_INSIGHT = 40                   # 이보다 자리가 적으면 한 줄 요약은 빼는 편이 낫다
REFRESH_AFTER = dt.timedelta(days=7)
SITE_URL = "https://ipo.mydon.kr"

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

# 이모지·기호는 스레드가 UTF-8 바이트 수로 세므로 글자 수와 따로 계산한다.
WIDE_RANGES = (
    (0x1F000, 0x1FAFF), (0x1F1E6, 0x1F1FF), (0x2600, 0x27BF),
    (0x2B00, 0x2BFF), (0xFE0F, 0xFE0F), (0x200D, 0x200D), (0x2700, 0x27BF),
)


class ThreadsError(RuntimeError):
    """Threads API·Worker 호출 실패."""


# ────────────────────────────────────────────── 텍스트 계산
def threads_len(text: str) -> int:
    """스레드가 세는 글자 수 — 이모지는 UTF-8 바이트, 나머지는 1자."""
    total = 0
    for ch in str(text):
        code = ord(ch)
        if any(lo <= code <= hi for lo, hi in WIDE_RANGES):
            total += len(ch.encode("utf-8"))
        else:
            total += 1
    return total


def shorten(text: str, budget: int) -> str:
    """budget 안에 들어가게 자르되, 가능하면 문장 경계에서 끊는다."""
    if budget <= 0:
        return ""
    if threads_len(text) <= budget:
        return text
    out = ""
    for ch in text:
        if threads_len(out + ch) > budget - 1:
            break
        out += ch
    out = out.rstrip()
    for sep in ("다. ", ". ", "요. ", "· "):
        idx = out.rfind(sep)
        if idx >= len(out) * 0.5:
            return out[: idx + len(sep)].strip()
    return out.rstrip(" ,·-…") + "…"


def clean_text(value, limit: int = 200) -> str:
    s = " ".join(str(value or "").split())
    return s[:limit].strip()


# ────────────────────────────────────────────── data.json → 포스트 재료
def day_label(day: dt.date) -> str:
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def _price(entry: dict) -> str:
    return clean_text(entry.get("price") or entry.get("ipoPrice"), 40)


def _equal_note(entry: dict) -> str:
    """균등 최소증거금 — '20주 · 증거금률 50%' → '균등 20주 60,000원'."""
    me = entry.get("minEqual") if isinstance(entry.get("minEqual"), dict) else {}
    shares = me.get("shares") or entry.get("minShares")
    deposit = clean_text(me.get("deposit"), 30)
    if shares and deposit:
        return f"균등 {shares}주 {deposit}"
    if entry.get("minSubscription"):
        return "최소 " + clean_text(entry.get("minSubscription"), 30)
    if shares:
        return f"균등 {shares}주"
    return ""


def _deadline(entry: dict, day: dt.date) -> str:
    label = clean_text(entry.get("closeDateLabel"), 12)
    if label:
        return label
    due = parse_day(entry.get("closeDate") or entry.get("end"), ref=day)
    return f"{due.month}/{due.day}" if due else ""


def _refund(entry: dict, day: dt.date) -> str:
    """환불일 — 일정 데이터의 ISO 날짜(2026-12-17)는 '12/17' 로 줄인다."""
    raw = clean_text(entry.get("refund") or entry.get("refundDate"), 14)
    if not raw:
        return ""
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", raw):
        stamp = parse_day(raw, ref=day)
        if stamp:
            return f"{stamp.month}/{stamp.day}"
    return raw


def _covers(entry: dict, day: dt.date) -> bool:
    """오늘 청약 기간에 걸린 종목인지 — 끝난 종목이 카드에 남아 있어도 거른다."""
    start = parse_day(entry.get("start"), ref=day)
    end = parse_day(entry.get("closeDate") or entry.get("end"), ref=day)
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def subscription_items(data: dict, day: dt.date) -> list[dict]:
    """오늘 청약 종목 — 오늘 카드(ipo.subscribe)와 일정(upcoming.subscribe)을 합쳐 이름으로 중복 제거.

    오늘 카드가 그날 기준으로 갱신되지 않았을 때(예: --date 로 다른 날을 볼 때)도 일정에서
    그날 기간에 걸린 종목을 채웁니다. 카드 쪽이 정보가 많아 먼저 둡니다.
    """
    ipo = data.get("ipo") or {}
    rows = [r for r in ipo.get("subscribe") or [] if isinstance(r, dict)]
    rows += [r for r in (ipo.get("upcoming") or {}).get("subscribe") or [] if isinstance(r, dict)]
    items, seen = [], set()
    for entry in rows:
        if not clean_text(entry.get("name")) or not _covers(entry, day):
            continue
        name = clean_text(entry.get("name"), 60)
        if not name or name in seen:
            continue
        seen.add(name)
        items.append({
            "name": name,
            "price": _price(entry),
            "equal": _equal_note(entry),
            "brokers": clean_text(entry.get("brokers"), 40),
            "deadline": _deadline(entry, day),
            "refund": _refund(entry, day),
        })
    return items


def _listing_price_note(entry: dict) -> str:
    """상장일 카드의 시세 줄 — 시초가/종가가 있으면 그것, 없으면 첫날 가격제한폭."""
    opened = clean_text(entry.get("openPrice"), 20)
    if opened:
        change = clean_text(entry.get("openChange"), 16)
        return f"시초 {opened}" + (f"({change})" if change else "")
    closed = clean_text(entry.get("closePrice"), 20)
    if closed:
        change = clean_text(entry.get("closeChange"), 16)
        return f"종가 {closed}" + (f"({change})" if change else "")
    band = clean_text(entry.get("priceBand"), 60)
    if band:
        band = band.replace(" ~ ", "~").replace(" ~", "~").replace("(60~400%)", "").strip()
        return "가격제한 " + band
    return ""


def listing_items(data: dict, day: dt.date) -> list[dict]:
    """오늘 상장 종목 — 오늘 카드(ipo.listing) + 일정(upcoming.listing)에서 같은 날짜."""
    ipo = data.get("ipo") or {}
    rows: list[dict] = []
    card = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
    if card.get("hasListing") and clean_text(card.get("name")):
        listed = parse_day(card.get("date"), ref=day) or parse_day(ipo.get("date"), ref=day)
        if listed is None or listed == day:
            rows.append(card)
    for entry in (ipo.get("upcoming") or {}).get("listing") or []:
        if isinstance(entry, dict) and parse_day(entry.get("date"), ref=day) == day:
            rows.append(entry)
    items, seen = [], set()
    for entry in rows:
        name = clean_text(entry.get("name"), 60)
        if not name or name in seen:
            continue
        seen.add(name)
        items.append({
            "name": name,
            "price": _price(entry),
            "note": _listing_price_note(entry),
        })
    return items


def insight_line(insights: dict) -> str:
    """insights.json 오늘 한 줄 — overview → summary → common 순."""
    today = (insights or {}).get("today") or {}
    for key in ("overview", "summary", "common"):
        value = today.get(key)
        if isinstance(value, list) and value:
            value = value[0]
        line = clean_text(value, 400)
        if line:
            return line
    return ""


# ────────────────────────────────────────────── 텍스트 조립
def sub_line(item: dict, level: int = 0) -> str:
    parts = [item["name"]]
    if item.get("price"):
        parts.append(item["price"])
    if level < 2 and item.get("equal"):
        parts.append(item["equal"])
    if level < 2 and item.get("brokers"):
        parts.append(item["brokers"])
    if item.get("deadline"):
        parts.append("마감 " + item["deadline"])
    if level == 0 and item.get("refund"):
        parts.append("환불 " + item["refund"])
    return "· " + " · ".join(parts)


def listing_line(item: dict, level: int = 0) -> str:
    parts = [item["name"]]
    if item.get("price"):
        parts.append(item["price"])
    if item.get("note") and level < 2:
        parts.append(item["note"])
    return "· " + " · ".join(parts)


def compose(subs: list[dict], lists: list[dict], insight: str, day: dt.date,
            level: int = 0, more_sub: int = 0, more_list: int = 0,
            max_len: int = MAX_LEN) -> str:
    lines = [f"📈 {day_label(day)} 공모주", ""]
    if subs:
        lines.append("[청약]")
        lines += [sub_line(it, level) for it in subs]
        if more_sub:
            lines.append(f"· 외 {more_sub}종목")
    if lists:
        if subs:
            lines.append("")
        lines.append("[상장 09:00]")
        lines += [listing_line(it, level) for it in lists]
        if more_list:
            lines.append(f"· 외 {more_list}종목")
    if not subs and not lists:
        lines.append("오늘은 청약·상장 일정이 없습니다.")
    body = "\n".join(lines)
    footer = f"전체 일정 {SITE_URL}"
    if insight:
        head = body + "\n\n💡 "
        tail = "\n\n" + footer
        room = max_len - threads_len(head) - threads_len(tail)
        if room >= MIN_INSIGHT:
            return head + shorten(insight, room) + tail
    return body + "\n\n" + footer


def build_post(data: dict, insights: dict, day: dt.date, max_len: int = MAX_LEN) -> dict:
    """500자에 들어가는 포스트를 고른다 — 넘치면 요약을 줄이고, 그다음 세부 정보, 그다음 종목 수."""
    subs = subscription_items(data, day)
    lists = listing_items(data, day)
    insight = insight_line(insights)
    caps = [(len(subs), len(lists)), (3, 2), (2, 1), (1, 1)]
    tried = set()
    for level in (0, 1, 2):
        for cap_s, cap_l in caps:
            cap_s, cap_l = min(cap_s, len(subs)), min(cap_l, len(lists))
            if (level, cap_s, cap_l) in tried:
                continue
            tried.add((level, cap_s, cap_l))
            text = compose(subs[:cap_s], lists[:cap_l], insight, day, level=level,
                           more_sub=len(subs) - cap_s, more_list=len(lists) - cap_l,
                           max_len=max_len)
            if threads_len(text) <= max_len:
                return {
                    "text": text, "length": threads_len(text), "chars": len(text),
                    "subscribe": len(subs), "listing": len(lists),
                    "shown_subscribe": cap_s, "shown_listing": cap_l, "level": level,
                    "insight": bool(insight) and "💡 " in text,
                }
    text = shorten(compose(subs[:1], lists[:1], "", day, level=2, max_len=max_len), max_len)
    return {
        "text": text, "length": threads_len(text), "chars": len(text),
        "subscribe": len(subs), "listing": len(lists),
        "shown_subscribe": min(1, len(subs)), "shown_listing": min(1, len(lists)),
        "level": 2, "insight": False,
    }


# ────────────────────────────────────────────── HTTP
def _http_json(method: str, url: str, params: dict | None = None,
               timeout: int = 20, bearer: str | None = None,
               body_json: dict | None = None) -> dict:
    """JSON 응답을 dict 로 돌려준다.

    · Threads Graph API 는 폼 인코딩(params), Worker(/threads/token)는 JSON 본문(body_json)을 쓴다.
    """
    body = None
    headers = {"User-Agent": "mydon-ipo-threads/1.0"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    if body_json is not None:
        body = json.dumps(body_json, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    elif params is not None:
        encoded = urllib.parse.urlencode(params).encode("utf-8")
        if method.upper() == "GET":
            url = url + ("&" if "?" in url else "?") + encoded.decode("utf-8")
        else:
            body = encoded
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
    req = urllib.request.Request(url, data=body, method=method.upper(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise ThreadsError(f"HTTP {e.code} {detail}")
    except urllib.error.URLError as e:
        raise ThreadsError(f"연결하지 못했습니다: {e.reason}")
    try:
        return json.loads(raw or "{}")
    except ValueError:
        raise ThreadsError("JSON 이 아닌 응답: " + raw[:120])


# ────────────────────────────────────────────── Threads Graph API
def create_container(base: str, user_id: str, text: str, token: str, timeout: int = 20) -> str:
    """1단계 — 텍스트 컨테이너 만들기. 아직 프로필에는 안 보인다."""
    res = _http_json(
        "POST",
        f"{base.rstrip('/')}/{urllib.parse.quote(str(user_id))}/threads",
        {"media_type": "TEXT", "text": text, "access_token": token},
        timeout,
    )
    container = str(res.get("id") or "").strip()
    if not container:
        raise ThreadsError("컨테이너 id 가 없습니다: " + json.dumps(res, ensure_ascii=False)[:200])
    return container


def publish_container(base: str, user_id: str, container_id: str, token: str,
                      timeout: int = 20, attempts: int = 3, sleep=time.sleep) -> str:
    """2단계 — 컨테이너 발행. '아직 처리 중' 응답만 잠깐 기다렸다 다시 시도한다."""
    last: ThreadsError | None = None
    for i in range(max(1, attempts)):
        try:
            res = _http_json(
                "POST",
                f"{base.rstrip('/')}/{urllib.parse.quote(str(user_id))}/threads_publish",
                {"creation_id": container_id, "access_token": token},
                timeout,
            )
            media = str(res.get("id") or "").strip()
            if media:
                return media
            last = ThreadsError("발행 id 가 없습니다: " + json.dumps(res, ensure_ascii=False)[:200])
        except ThreadsError as e:
            last = e
            if "not ready" not in str(e).lower() and "processing" not in str(e).lower():
                raise
        if i + 1 < attempts:
            sleep(2 + i * 3)
    raise last or ThreadsError("발행에 실패했습니다")


def refresh_long_lived(refresh_url: str, token: str, timeout: int = 20) -> tuple[str, int]:
    """장기 토큰 갱신(60일 연장) — 24시간 이상 지난 토큰만 된다."""
    res = _http_json("GET", refresh_url,
                     {"grant_type": "th_refresh_token", "access_token": token}, timeout)
    fresh = str(res.get("access_token") or "").strip()
    if not fresh:
        raise ThreadsError("새 토큰이 오지 않았습니다: " + json.dumps(res, ensure_ascii=False)[:200])
    try:
        expires = int(res.get("expires_in") or 0)
    except (TypeError, ValueError):
        expires = 0
    return fresh, expires


# ────────────────────────────────────────────── Worker 토큰 저장소
def worker_get_token(worker_url: str, api_key: str, timeout: int = 20) -> dict:
    return _http_json("GET", worker_url.rstrip("/") + "/threads/token", None, timeout, bearer=api_key)


def worker_save_token(worker_url: str, api_key: str, user_id: str, token: str,
                      refreshed_at: str, timeout: int = 20) -> dict:
    return _http_json("POST", worker_url.rstrip("/") + "/threads/token", None, timeout,
                      bearer=api_key,
                      body_json={"user_id": user_id, "access_token": token, "refreshed_at": refreshed_at})


def parse_ts(value) -> dt.datetime | None:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        stamp = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=KST)
    return stamp.astimezone(KST)


def iso_now(now: dt.datetime | None = None) -> str:
    return (now or dt.datetime.now(KST)).replace(microsecond=0).isoformat()


def resolve_credentials(worker_url: str, api_key: str, refresh_url: str,
                        env: dict | None = None,
                        now: dt.datetime | None = None) -> dict:
    """발행에 쓸 토큰을 정한다 — Worker → (7일 지났으면 갱신) → 환경 변수 fallback."""
    env = env if env is not None else os.environ
    now = now or dt.datetime.now(KST)
    notes: list[str] = []

    if worker_url and api_key:
        try:
            got = worker_get_token(worker_url, api_key)
        except ThreadsError as e:
            notes.append(f"Worker 토큰 조회 실패: {e}")
            got = {}
        if isinstance(got, dict) and got.get("configured") and got.get("access_token") and got.get("user_id"):
            user_id, token = str(got["user_id"]), str(got["access_token"])
            source = "worker"
            stamp = parse_ts(got.get("refreshed_at"))
            if stamp is None:
                notes.append("refreshed_at 이 없어 갱신 판단을 건너뜀")
            elif now - stamp >= REFRESH_AFTER:
                try:
                    token, expires = refresh_long_lived(refresh_url, token)
                    worker_save_token(worker_url, api_key, user_id, token, iso_now(now))
                    source = "worker(refreshed)"
                    notes.append(f"토큰 갱신(expires_in {expires}s)")
                except ThreadsError as e:
                    notes.append(f"토큰 갱신 실패 — 기존 토큰으로 시도: {e}")
            else:
                notes.append(f"최근 갱신({got.get('refreshed_at')}) — 그대로 사용")
            return {"status": "ready", "user_id": user_id, "token": token,
                    "source": source, "notes": notes}
        if isinstance(got, dict) and not got.get("configured"):
            notes.append("Worker 에 저장된 스레드 토큰이 없음")
    elif not worker_url or not api_key:
        notes.append("PUSH_WORKER_URL·PUSH_API_KEY 가 없어 Worker 토큰은 건너뜀")

    env_token = str(env.get("THREADS_ACCESS_TOKEN") or "").strip()
    env_user = str(env.get("THREADS_USER_ID") or "").strip()
    if env_token and env_user:
        return {"status": "ready", "user_id": env_user, "token": env_token,
                "source": "env", "notes": notes}
    if env_token and not env_user:
        notes.append("THREADS_USER_ID 가 없어 환경 변수 토큰을 쓸 수 없음")
    return {"status": "skip", "user_id": "", "token": "", "source": "", "notes": notes}


# ────────────────────────────────────────────── 실행
def weekday_name(day: dt.date) -> str:
    return WEEKDAYS[day.weekday()]


def skip_reason(day: dt.date, post: dict) -> str:
    if day.weekday() >= 5:
        return f"주말({weekday_name(day)})이라 발행하지 않습니다 — 평일 아침 전용"
    if not post["subscribe"] and not post["listing"]:
        return "오늘 청약·상장이 0건이라 발행하지 않습니다 — 도배 방지"
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="마이돈 공모주 스레드 자동 포스팅")
    ap.add_argument("--date", default="", help="YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--data", default=os.path.join(HERE, "data.json"))
    ap.add_argument("--insights", default=os.path.join(HERE, "insights.json"))
    ap.add_argument("--dry-run", action="store_true", help="API 호출 없이 텍스트·글자 수만 확인")
    ap.add_argument("--force", action="store_true", help="주말·0건이어도 강제로 발행")
    ap.add_argument("--worker", default=os.environ.get("PUSH_WORKER_URL", ""))
    ap.add_argument("--api-key", default=os.environ.get("PUSH_API_KEY", ""))
    ap.add_argument("--token", default="", help="토큰 직접 지정(Worker·환경 변수보다 우선)")
    ap.add_argument("--user-id", default="", help="스레드 user id 직접 지정")
    ap.add_argument("--base", default=API_BASE)
    ap.add_argument("--refresh-url", default=REFRESH_URL)
    args = ap.parse_args(argv)

    day = parse_day(args.date, ref=dt.datetime.now(KST).date()) if args.date else dt.datetime.now(KST).date()
    if not day:
        raise SystemExit(f"--date 형식이 잘못됐습니다: {args.date}")

    def load(path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as e:
            raise SystemExit(f"읽지 못했습니다: {path} ({e})")

    post = build_post(load(args.data), load(args.insights), day)
    print(f"[threads] {day.isoformat()} {weekday_name(day)} — 청약 {post['subscribe']}종목 · "
          f"상장 {post['listing']}종목 · 본문 {post['length']}/{MAX_LEN}자"
          f" (레벨 {post['level']}, 요약 {'포함' if post['insight'] else '없음'})")
    print("─" * 40)
    print(post["text"])
    print("─" * 40)

    if args.dry_run:
        reason = skip_reason(day, post)
        print("dry-run: API 호출 없이 종료" + (f" — {reason}" if reason else " — 발행 대상"))
        return 0

    reason = skip_reason(day, post)
    if reason and not args.force:
        print(f"건너뜀: {reason}. (--force 로 강제할 수 있습니다)")
        return 0

    if args.token and args.user_id:
        creds = {"status": "ready", "user_id": args.user_id, "token": args.token,
                 "source": "cli", "notes": []}
    else:
        creds = resolve_credentials(args.worker, args.api_key, args.refresh_url)
    for note in creds["notes"]:
        print(f"  · {note}")
    if creds["status"] != "ready":
        print("건너뜀: 스레드 토큰이 아직 없습니다 — Worker(/threads/token) 또는 "
              "THREADS_ACCESS_TOKEN·THREADS_USER_ID 를 채우면 바로 가동됩니다.")
        return 0
    print(f"토큰: {creds['source']} · user {creds['user_id']}")

    try:
        container = create_container(args.base, creds["user_id"], post["text"], creds["token"])
        print(f"컨테이너: {container}")
        media = publish_container(args.base, creds["user_id"], container, creds["token"])
    except ThreadsError as e:
        print(f"실패: {e}")
        return 1
    print(f"발행 완료: {media}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
