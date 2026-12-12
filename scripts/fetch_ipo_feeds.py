#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""공모주 채널 영상 + 38커뮤니케이션 청약 일정 수집기 (API 키 불필요).

가져오는 것
  1) YouTube 채널 RSS  — '공모주한잔', '공모주투자의법칙(공주)', '슈엔슈' 최신 영상 제목·URL·업로드 시각
  2) 38커뮤니케이션 공모주 청약일정 표 — 종목명·청약기간·확정/희망 공모가·경쟁률·주관사
     (+ IPO 신규상장 일정 `?o=nw` — 상장일·확정 공모가·시초가·첫날종가)
  3) 네이버 블로그 4곳(슈엔슈·전광석화·안선생·아이언) RSS — `--insights` 일 때 공모주·청약 글을 insights.json 에 덧붙임

저장/출력
  기본은 feeds.json 을 갱신하고, 지난 실행(feeds.json)과 비교해 새 영상·새 일정만 요약 출력합니다.
  data.json(사람이 쓰는 화면 데이터)은 기본 동작에서 건드리지 않습니다.

  --sync-data 를 붙이면 data.json 의 공모주 전체 일정(ipo.upcoming)과 ipo.next,
  ipo.nextListing 을 38커뮤니케이션 최신 표 기준으로 자동 병합 갱신하고, 오늘 카드도 채웁니다.
  · 오늘 날짜·시각(date·dateLabel·updatedAt·updatedLabel — 최상위와 ipo 양쪽)을 KST 실행 시각으로 적습니다.
  · ipo.subscribe(오늘 청약) — 38 청약일정 표에서 오늘 청약 기간에 걸린 종목만 만들어 넣고,
    청약이 끝난 종목은 뺍니다.
  · ipo.listing(오늘 상장) — 38 신규상장 표(?o=nw)에서 오늘 상장 종목을 만들어 넣고,
    오늘 상장이 없으면 {hasListing: false, body: '다음은 …'}으로 둡니다.
    종목코드·공모가는 상장 카드에 넣어 두므로 09:05 '시초가 보강'(fetch_listing_price.py)이 코드 없이 돕니다.
  · 이미 오늘 날짜(ipo.date == 오늘)에 피클이나 사람이 채워 둔 정밀 필드(minEqual·opinion·
    expectedProRata·시초가·종가·points·lockupRate·floatSummary 등)는 같은 종목이면 지우지 않고 보존합니다.
    같은 종목·같은 날이면 자동값이 비었을 때 기존 값을 그대로 쓰고, 다른 종목으로 바뀌면 새로 만듭니다.
    공모가가 희망가에서 확정가로 바뀌면 희망가로 계산한 minEqual·minSubscription·fullSubscription·marketCap을
    비우고(다시 확인 필요) 로그로 알립니다.
  · 이미 채워진 정밀 필드(minShares·lockupRate·marketCap·minSubscription·fee·
    equalShares·expectedProRata·proRata10Shares·fullSubscription·opinion 등)는
    같은 종목명이면 지우지 않고 그대로 보존합니다.
    - minShares(증권신고서 기준 최소 청약 주수)는 표에 없으므로 병합 후에도 남습니다.
      새로 추가된 종목처럼 값이 비어 있으면 'minShares 미확인(10주 추정)' 으로 알려 줍니다.
  · 새로 나온 종목은 38 상세 페이지에서 시장구분·종목코드·환불일을 한 번 더 읽어 채웁니다.
  · 내용이 실제로 바뀌었을 때만 data.json 을 쓰고, scripts/generate_banner.py 로
    banner.png 도 함께 다시 만듭니다(--no-banner 로 생략).

사용법
  python3 scripts/fetch_ipo_feeds.py
  python3 scripts/fetch_ipo_feeds.py --dry-run          # 파일을 쓰지 않고 결과만
  python3 scripts/fetch_ipo_feeds.py --out feeds.json
  python3 scripts/fetch_ipo_feeds.py --sync-data        # + data.json 전체 일정 자동 병합
  python3 scripts/fetch_ipo_feeds.py --sync-data --dry-run

market.json (공모주 시장 수급 온도계)
  --sync-data 로 받은 신규상장 표(`?o=nw`)를 scripts/fetch_market.py 에 넘겨
  시장 온도계용 market.json 도 함께 갱신합니다(독립 파일 · 실패해도 피드 갱신은 계속).
  단독 실행: python3 scripts/fetch_market.py [--dry-run|--no-index|--no-listings]

lockup.json (상장 후 보호예수·의무보유 해제 일정)
  --sync-data 에서 38 종목 상세 페이지(`?o=v&no=`)의 `4.공모후 유통가능 물량` 표와
  `수요예측결과`(기간별 의무보유확약)를 scripts/lockup_calendar.py 로 파싱해 lockup.json 을
  갱신합니다. 상세 HTML 은 data.json 병합과 공유해 한 번만 받습니다(실패해도 나머지는 계속).
  단독 실행: python3 scripts/lockup_calendar.py [--dry-run|--no-fetch]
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
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

KST = dt.timezone(dt.timedelta(hours=9))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
CHANNELS = [
    {"name": "공모주한잔", "channel_id": "UC8kMkLj4kAqMTeOeVQgxyUg", "url": "https://www.youtube.com/@공모주한잔"},
    {"name": "공모주투자의법칙(공주)", "channel_id": "UCstq1xNCuEIR43dM3CMop3g", "url": "https://www.youtube.com/@공모주투자의법칙"},
    # 슈엔슈 채널은 ELS·국채·시장 점검도 올려서, 인사이트 탭에는 제목에 공모주·청약이 있는 영상만 넣습니다.
    {"name": "슈엔슈", "channel_id": "UCkj9DORrXoTMdCeaWRj1Thg", "url": "https://www.youtube.com/@xuenxu",
     "insight_keywords": ["공모주", "청약"]},
]
INSIGHT_CHANNELS = [
    {"name": "주식애소리", "channel_id": "UC6Dbyc-0DV-I-iUoS2KqNoA", "url": "https://www.youtube.com/@stock_babysound"},
    {"name": "경제적자유민족", "channel_id": "UCGQEzAvR0kOH5pj7aLI2f3w", "url": "https://www.youtube.com/@gyungja"},
    {"name": "소유보다 경험 - 아이언 / 공모주", "channel_id": "UCPHt56f4p6wVsPIDttxXZ2g", "url": "https://www.youtube.com/@iron_invest"},
]
SCHEDULE_URL = "http://www.38.co.kr/html/fund/index.htm?o=k"
NEW_LISTING_URL = "http://www.38.co.kr/html/fund/index.htm?o=nw"
DETAIL_URL = "http://www.38.co.kr/html/fund/?o=v&no={no}"
SCHEDULE_SOURCE = "38커뮤니케이션 공모주 청약일정"
WEEKDAY_KO = "일월화수목금토"          # date.weekday() 0=월

# ipo.next 에서 38표에서 나오지 않는 수동/AI 보강 필드 — 같은 종목명이면 보존
MANUAL_NEXT_KEYS = [
    "lockupRate", "marketCap", "minSubscription", "fee", "equalShares",
    "expectedProRata", "proRata10Shares", "fullSubscription", "listingDate", "opinion",
    "minShares",
]
NEXT_ORDER = [
    "name", "period", "price", "brokers", "memo", "closeDate", "closeDateLabel",
    "closeNote", "ipoPrice", "minShares", *MANUAL_NEXT_KEYS[:8], "refundDate", "listingDate", "opinion",
]
NEXTLISTING_ORDER = ["name", "period", "price", "brokers", "memo"]


# ---------------------------------------------------------------- HTTP
def http(url: str, timeout: int = 30, tries: int = 3) -> bytes:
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


# ---------------------------------------------------------------- YouTube RSS
def youtube_video_details(video_ids):
    """YouTube Data API 로 영상 길이와 LIVE 방송 여부를 확인합니다.

    제목에 LIVE·라이브·실시간이 없는 라이브 다시보기도 liveStreamingDetails 로 잡아
    인사이트 쪽 LIVE 규칙(2시간 이상 제외)에 넘깁니다.
    """
    durations, live = {}, set()
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        print("YouTube duration lookup: YOUTUBE_API_KEY missing")
        return durations, live
    for offset in range(0, len(video_ids), 50):
        ids = video_ids[offset:offset + 50]
        query = urllib.parse.urlencode({"id": ",".join(ids), "part": "contentDetails,snippet,liveStreamingDetails",
                                        "fields": "items(id,contentDetails/duration,snippet/liveBroadcastContent,liveStreamingDetails/actualStartTime)"})
        request = urllib.request.Request("https://www.googleapis.com/youtube/v3/videos?" + query,
                                         headers={"X-Goog-Api-Key": key})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                items = json.load(response).get("items", [])
        except (OSError, ValueError) as exc:
            print("YouTube duration lookup failed:", getattr(exc, "code", type(exc).__name__))
            break
        for item in items:
            if item.get("id") not in ids:
                continue
            broadcast = item.get("snippet", {}).get("liveBroadcastContent")
            if broadcast in ("live", "upcoming") or item.get("liveStreamingDetails"):
                live.add(item["id"])
            if broadcast in ("live", "upcoming"):
                continue
            raw = item.get("contentDetails", {}).get("duration", "")
            match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", raw)
            if match:
                days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
                total = ((days * 24 + hours) * 60 + minutes) * 60 + seconds
                if total:
                    durations[item["id"]] = total
    print(f"YouTube durations: {len(durations)}/{len(video_ids)} (LIVE {len(live)}개)")
    return durations, live


def youtube_videos(channel: dict, limit: int = 5, with_description: bool = False) -> dict:
    feed = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['channel_id']}"
    raw = http(feed)
    root = ET.fromstring(raw)
    ns = {
        "a": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
        "media": "http://search.yahoo.com/mrss/",
    }
    videos = []
    for entry in root.findall("a:entry", ns):
        video_id = (entry.findtext("yt:videoId", default="", namespaces=ns) or "").strip()
        title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
        published = (entry.findtext("a:published", default="", namespaces=ns) or "").strip()
        if not video_id:
            continue
        video = {
            "videoId": video_id,
            "title": title,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "published": published,
        }
        media = entry.find("media:group/media:content", ns)
        if media is not None and media.get("duration"):
            video["lengthSeconds"] = media.get("duration")
        if with_description:
            description = entry.findtext("media:group/media:description", default="", namespaces=ns) or ""
            lines = [" ".join(line.split()) for line in description.splitlines() if line.strip()]
            video["description"] = "\n".join(lines)[:2000]
        videos.append(video)
        if len(videos) >= limit:
            break
    channel_name = (root.findtext("a:title", default="", namespaces=ns) or channel["name"]).strip()
    return {
        "name": channel["name"],
        "channelTitle": channel_name,
        "channelId": channel["channel_id"],
        "channelUrl": channel["url"],
        "latest": videos[0] if videos else None,
        "videos": videos,
    }


# ---------------------------------------------------------------- 38커뮤니케이션
class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
            self.tables[-1].append(self._row)
        elif tag in ("td", "th"):
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).replace("\xa0", " ").strip()
            self._row.append(text)
            self._cell = None
        elif tag == "tr":
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def parse_38(html: str) -> dict:
    p = _Tables()
    p.feed(html)
    schedule: list[dict] = []
    listings: list[dict] = []
    for table in p.tables:
        header = [clean(c) for c in (table[0] if table else [])]
        if "종목명" in header and any("공모주" in c and "일정" in c for c in header):
            for row in table[1:]:
                cells = [clean(c) for c in row]
                if len(cells) < 6 or not cells[0]:
                    continue
                schedule.append(
                    {
                        "name": cells[0],
                        "period": cells[1],
                        "price_fixed": cells[2],
                        "price_band": cells[3],
                        "competition": cells[4],
                        "brokers": cells[5],
                    }
                )
        for idx, row in enumerate(table):
            if row and "신규상장" in row[0]:
                for follow in table[idx + 1 :]:
                    text = clean(follow[0] if follow else "")
                    m = re.match(r"^(\d{2}/\d{2})\s+(.+)$", text)
                    if m:
                        listings.append({"date": m.group(1), "name": m.group(2).strip()})

    def sort_key(item: dict) -> str:
        m = re.search(r"\d{4}\.\d{2}\.\d{2}", item.get("period", ""))
        return m.group(0) if m else "9999.99.99"

    schedule.sort(key=sort_key)
    return {"schedule": schedule, "listings": listings}


def schedule_end(item: dict) -> str:
    """'2026.11.18~11.19' → '2026-11-19' (연도가 없으면 청약 시작 연도를 씁니다)."""
    period = item.get("period", "")
    years = re.findall(r"\d{4}", period)
    m = re.match(r"(\d{4})\.(\d{2})\.(\d{2})\s*~\s*(?:(\d{4})\.)?(\d{2})\.(\d{2})", period)
    if not m:
        return ""
    year = m.group(4) or m.group(1)
    return f"{year}-{m.group(5)}-{m.group(6)}"


def schedule_start(item: dict) -> str:
    """'2026.11.18~11.19' → '2026-11-18'."""
    m = re.match(r"(\d{4})\.(\d{2})\.(\d{2})", item.get("period", ""))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def iso(date: dt.date) -> str:
    return date.isoformat()


def parse_iso(value: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def short_day(date: dt.date) -> str:
    """2026-11-24 → '11/24(화)' — app.js shortDay 와 같은 표기."""
    return f"{date.month}/{date.day}(" + WEEKDAY_KO[(date.weekday() + 1) % 7] + ")"


def short_label(value: str) -> str:
    """'2026-11-24' → '11/24(화)' (못 읽으면 원문 반환)."""
    d = parse_iso(value)
    return short_day(d) if d else (value or "")


def add_business_days(date: dt.date, days: int) -> dt.date:
    """영업일(월~금)만 세어 며칠 뒤 — 공휴일은 못 세므로 상세 페이지 환불일을 우선합니다."""
    added = 0
    while added < days:
        date += dt.timedelta(days=1)
        if date.weekday() < 5:
            added += 1
    return date


def brokers_label(raw: str) -> str:
    """'한국투자증권,유안타증권' → '한국투자증권 · 유안타증권'."""
    parts = [p.strip() for p in re.split(r"[,·]", raw or "") if p.strip()]
    return " · ".join(parts)


def price_label(fixed: str, band: str) -> str:
    """표의 확정/희망 공모가 → 화면 표기('확정 7,000원' · '희망 15,000~17,800원')."""
    fixed = (fixed or "").strip()
    band = (band or "").strip()
    if fixed not in ("", "-"):
        return f"확정 {fixed}원"
    if band and band != "-":
        low, _, high = band.partition("~")
        if high and low.replace(",", "") == high.replace(",", ""):
            return f"희망 {low.strip()}원"
        return f"희망 {band}원"
    return ""


def parse_new_listings(html: str) -> list[dict]:
    """IPO 신규상장 일정 표(?o=nw) → [{name, date, ipoPrice, open, openChange, close}].

    열: 기업명 · 신규상장일 · 현재가 · 전일비 · 공모가 · 공모가대비등락률 ·
        시초가 · 시초/공모(%) · 첫날종가. 아직 상장 전이면 '-'·'예정'.
    """
    p = _Tables()
    p.feed(html)
    out: list[dict] = []
    for table in p.tables:
        head_idx = None
        for idx, row in enumerate(table[:4]):
            cells = [clean(c) for c in row]
            if "기업명" in cells and "신규상장일" in cells:
                head_idx = idx
                break
        if head_idx is None:
            continue
        for row in table[head_idx + 1 :]:
            cells = [clean(c) for c in row]
            if len(cells) < 5 or not cells[0] or cells[0] == "기업명":
                continue
            m = re.match(r"(\d{4})/(\d{2})/(\d{2})", cells[1])
            if not m:
                continue
            out.append(
                {
                    "name": cells[0],
                    "date": f"{m.group(1)}-{m.group(2)}-{m.group(3)}",
                    "ipoPrice": cells[4].strip() if len(cells) > 4 else "",
                    "open": cells[6].strip() if len(cells) > 6 else "",
                    "openChange": cells[7].strip() if len(cells) > 7 else "",
                    "close": cells[8].strip() if len(cells) > 8 else "",
                }
            )
    return out


def detail_nos(html: str) -> dict[str, str]:
    """페이지의 종목 상세 링크(o=v&no=…) → {종목명: no}."""
    return {
        name.strip(): no
        for no, name in re.findall(r"o=v&(?:amp;)?no=(\d+)[^>]*>\s*(?:<font[^>]*>)?([^<]+)", html)
        if name.strip()
    }


def parse_detail(html: str) -> dict:
    """38 종목 상세 페이지 → {market, code, refund} (못 읽은 키는 빠집니다)."""
    text = re.sub(r"<script.*?</script>", "", html, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text.replace("\xa0", " "))
    text = text.replace("&nbsp;", " ")      # 38 상세는 &nbsp; 를 글자로 넣는 페이지가 있다
    text = re.sub(r"\s+", " ", text)
    out: dict = {}
    m = re.search(r"시장구분\s+([가-힣]+)\s+종목코드\s+([0-9A-Z]{6})", text, flags=re.I)
    if m:
        out["market"] = m.group(1)
        out["code"] = m.group(2)
    m = re.search(r"환불일\s+(\d{4})\.(\d{2})\.(\d{2})", text)
    if m:
        out["refund"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return out


def fetch_detail(no: str) -> dict:
    if not no:
        return {}
    try:
        return parse_detail(decode_kr(http(DETAIL_URL.format(no=no), timeout=20, tries=2)))
    except Exception as exc:  # noqa: BLE001 — 상세 페이지 실패는 전체를 막지 않게
        print(f"  ! 상세 페이지(no={no}) 실패: {exc}", file=sys.stderr)
        return {}


def _cell_after(cells: list[str], label: str) -> str:
    """표 한 행에서 label 바로 다음 칸 — 값이 비었으면 빈 문자열(다음 라벨을 값으로 쓰지 않게)."""
    for i, cell in enumerate(cells):
        if cell == label:
            return cells[i + 1] if i + 1 < len(cells) else ""
    return ""


def _int_from(text: str) -> int | None:
    """'19,000 원'·'1,400,000 주' → 19000 · 1400000."""
    m = re.search(r"\d[\d,]*", text or "")
    if not m:
        return None
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return None


def parse_spec(html: str) -> dict:
    """38 종목 상세 페이지 → 상세 스펙(확정공모가·주관사·확약률·최소청약주수).

    값이 표에 없거나 아직 확정 전('-')이면 그 키를 넣지 않습니다(추정 금지).
    · competition  기관경쟁률 '173.42:1' — 수요예측이 끝나야 채워집니다.
    · lockupRate   의무보유확약 '0.57%' — 경쟁률이 있을 때(수요예측 종료)만 신뢰합니다.
    · ipoPrice     확정공모가(원) — 확정 전이면 없음.
    · brokers      주간사 '유진투자증권 · 신영증권'.
    · minShares    일반청약자 '최저 : 10 주' — 표에 숫자가 있을 때만.
    · totalShares  총공모주식수(공모 물량, 상장 후 총주식수가 아님).
    """
    try:
        parser = _Tables()
        parser.feed(html)
    except Exception:  # noqa: BLE001 — 깨진 HTML 이 일정 수집을 막지 않게
        return {}
    out: dict = {}
    competition = ""
    rate = ""
    for table in parser.tables:
        rows = [[clean(c) for c in row] for row in table]
        for cells in rows:
            if not any(cells):
                continue
            if "ipoPrice" not in out and "확정공모가" in cells:
                value = _cell_after(cells, "확정공모가")
                m = re.match(r"^([\d,]+)\s*원?$", value or "")
                if m:
                    out["ipoPrice"] = int(m.group(1).replace(",", ""))
            if "brokers" not in out and "주간사" in cells:
                brokers = brokers_label(_cell_after(cells, "주간사"))
                if brokers:
                    out["brokers"] = brokers
            if "totalShares" not in out and "총공모주식수" in cells:
                shares = _int_from(_cell_after(cells, "총공모주식수"))
                if shares:
                    out["totalShares"] = shares
            if not competition and "기관경쟁률" in cells:
                value = _cell_after(cells, "기관경쟁률")
                if re.fullmatch(r"[\d.,]+\s*:\s*1", value or ""):
                    competition = value
            if not rate and "의무보유확약" in cells:
                value = _cell_after(cells, "의무보유확약")
                if re.fullmatch(r"[\d.]+\s*%", value or ""):
                    rate = value.replace(" ", "")
            if "minShares" not in out:
                for cell in cells:
                    m = re.match(r"^최저\s*:\s*([\d,]+)\s*주$", cell)
                    if m:
                        shares = int(m.group(1).replace(",", ""))
                        if shares > 1:
                            out["minShares"] = shares
                        break
    # 0.00% 는 수요예측이 끝난 뒤(경쟁률이 있는 표)에만 의미가 있습니다.
    if rate and (competition or not rate.startswith("0.00")):
        out["lockupRate"] = rate
    if competition:
        out["competition"] = competition
    return out


def shares_label(count: int | None) -> str:
    """2167869 → '216.8만 주' · 123456789 → '1.2억 주'."""
    if not count:
        return ""
    if count >= 100_000_000:
        return f"{count / 100_000_000:.1f}억 주"
    if count >= 10_000:
        return f"{count / 10_000:.1f}만 주"
    return f"{count:,}주"


def float_summary(spec: dict, table: dict, price_text) -> str:
    """보호예수 표의 유통가능 물량 + 확정공모가 → '36.81% (216.8만 주 · 약 412억)'."""
    shares = (table or {}).get("floatableShares")
    rate = (table or {}).get("floatableRate")
    if not shares or rate is None:
        return ""
    label = shares_label(shares)
    # '2,000원'처럼 확정가일 때만 금액을 계산합니다('희망 20,000~24,000원'은 제외).
    fixed = re.fullmatch(r"\s*([\d,]+)\s*원\s*", str(price_text or ""))
    price = int(fixed.group(1).replace(",", "")) if fixed else None
    price = price or (spec or {}).get("ipoPrice")
    if not price:
        return f"{rate:.2f}% ({label})" if label else f"{rate:.2f}%"
    value = shares * price
    eok = f"{value / 100_000_000:.1f}".removesuffix(".0")
    if value >= 10_000_000_000:        # 100억 이상은 정수로 — '약 412억'
        eok = f"{value / 100_000_000:.0f}"
    return f"{rate:.2f}% ({label} · 약 {eok}억)" if label else f"{rate:.2f}% (약 {eok}억)"


def fetch_spec_shared(no: str) -> dict:
    """detail_html 캐시를 쓰는 parse_spec — 보호예수 수집과 HTML 을 공유합니다."""
    html = detail_html(no)
    return parse_spec(html) if html else {}


def enrich_specs(data: dict, link_nos: dict[str, str], html_fn=None,
                 detail_fn=None) -> tuple[bool, list[str]]:
    """오늘 청약·다음 청약·전체 일정·오늘 상장의 빈 상세 필드를 38 상세 페이지로 채웁니다.

    채우는 것: 확약률(lockupRate) · 상장일 유통물량(floatSummary) · 주관사(brokers) ·
    최소청약주수(minShares) · 확정공모가(ipoPrice).
    · 이미 값이 있는 항목은 절대 덮어쓰지 않습니다(수동·다른 루틴이 채운 값 보존).
    · minShares 는 38 표에 숫자가 있을 때만 — 없으면 '미확인'으로 남겨 둡니다.
    반환: (내용이 바뀌었는지, 로그 줄)
    """
    ipo = (data or {}).get("ipo") or {}
    up = ipo.get("upcoming") if isinstance(ipo.get("upcoming"), dict) else {}
    listing = ipo.get("listing") if isinstance(ipo.get("listing"), dict) else {}
    next_item = ipo.get("next") if isinstance(ipo.get("next"), dict) else {}

    targets: list[tuple[dict, tuple[str, ...], str]] = []
    for it in ipo.get("subscribe") or []:
        if isinstance(it, dict):
            targets.append((it, ("ipoPrice", "brokers", "lockupRate", "minShares"), "오늘 청약"))
    if next_item.get("name"):
        targets.append((next_item, ("ipoPrice", "brokers", "lockupRate", "minShares"), "다음 청약"))
    for it in up.get("subscribe") or []:
        if isinstance(it, dict):
            targets.append((it, ("brokers", "lockupRate", "minShares"), "청약 예정"))
    for it in up.get("listing") or []:
        if isinstance(it, dict):
            targets.append((it, ("brokers",), "상장 예정"))
    if listing.get("hasListing") and listing.get("name"):
        targets.append((listing, ("brokers", "lockupRate", "floatSummary"), "오늘 상장"))

    html_fn = html_fn or detail_html
    if detail_fn is None:
        try:
            from lockup_calendar import parse_lockup_tables as detail_fn  # noqa: N813
        except Exception:  # noqa: BLE001 — 보호예수 모듈이 없어도 확약률·주관사는 채웁니다
            detail_fn = lambda _html: {}  # noqa: E731

    specs: dict[str, dict] = {}
    tables: dict[str, dict] = {}
    notes: list[str] = []
    changed = False
    seen: set[tuple[int, str]] = set()
    for item, keys, where in targets:
        name = str(item.get("name") or "").strip()
        if not name or not any(not item.get(k) for k in keys):
            continue
        no = link_nos.get(name, "")
        if not no:
            continue
        if no not in specs:
            html = html_fn(no) or ""
            specs[no] = parse_spec(html) if html else {}
            try:
                tables[no] = detail_fn(html) if html else {}
            except Exception:  # noqa: BLE001
                tables[no] = {}
        spec = specs[no]
        if not spec and not tables.get(no):
            continue
        filled: dict[str, str] = {}
        if "ipoPrice" in keys and not item.get("ipoPrice"):
            price = spec.get("ipoPrice")
            if price:
                filled["ipoPrice"] = f"{price:,}원"
        if "brokers" in keys and not item.get("brokers"):
            if spec.get("brokers"):
                filled["brokers"] = spec["brokers"]
        if "lockupRate" in keys and not item.get("lockupRate"):
            if spec.get("lockupRate"):
                filled["lockupRate"] = spec["lockupRate"]
        if "minShares" in keys and not item.get("minShares"):
            if isinstance(spec.get("minShares"), int) and spec["minShares"] > 1:
                filled["minShares"] = spec["minShares"]
        if "floatSummary" in keys and not item.get("floatSummary"):
            summary = float_summary(spec, tables.get(no) or {},
                                    item.get("ipoPrice") or spec.get("ipoPrice"))
            if summary:
                filled["floatSummary"] = summary
        if not filled:
            continue
        marker = (id(item), name)
        if marker in seen:
            continue
        seen.add(marker)
        item.update(filled)
        changed = True
        notes.append(f"상세 보강({where}) {name}: " +
                     " · ".join(f"{k}={v}" for k, v in filled.items()))
    return changed, notes


# 같은 실행에서 parse_detail·parse_spec·보호예수 표 파싱이 상세 페이지를 두 번 받지 않게 하는 캐시.
_DETAIL_HTML: dict[str, str] = {}


def detail_html(no: str) -> str:
    """38 상세 페이지 HTML — 실행 중 한 번만 요청합니다(실패는 빈 문자열로 기억)."""
    if not no:
        return ""
    if no in _DETAIL_HTML:
        return _DETAIL_HTML[no]
    try:
        _DETAIL_HTML[no] = decode_kr(http(DETAIL_URL.format(no=no), timeout=20, tries=2))
        time.sleep(0.4)          # 38 서버를 배려하는 간격
    except Exception as exc:  # noqa: BLE001 — 상세 실패가 전체를 막지 않게
        print(f"  ! 상세 페이지(no={no}) 실패: {exc}", file=sys.stderr)
        _DETAIL_HTML[no] = ""
    return _DETAIL_HTML[no]


def fetch_detail_shared(no: str) -> dict:
    """detail_html 캐시를 쓰는 fetch_detail — 보호예수 수집과 HTML 을 공유합니다."""
    html = detail_html(no)
    return parse_detail(html) if html else {}


def sync_lockup(here: str, data: dict, link_nos: dict[str, str], now: dt.datetime,
                dry_run: bool = False, recent: list[dict] | None = None) -> dict:
    """38 상세의 보호예수 표 → lockup.json. 실패해도 일정·배너·페이지 생성은 계속합니다."""
    try:
        from lockup_calendar import (build_lockup, data_items, load_previous,
                                     parse_lockup_tables, write_lockup)
    except Exception as exc:  # noqa: BLE001
        print(f"보호예수 모듈을 불러오지 못했습니다: {exc}", file=sys.stderr)
        return {}

    path = os.path.join(here, "lockup.json")
    previous = load_previous(path)
    items = data_items(data, link_nos, previous, extra=recent)

    def detail_fn(no: str):
        html = detail_html(no)
        if not html:
            return {}, {"state": "pending"}
        return parse_detail(html), parse_lockup_tables(html)

    try:
        payload, changed, notes = build_lockup(previous, items, now.date(), now, detail_fn)
    except Exception as exc:  # noqa: BLE001 — 보호예수 실패가 피드·일정 갱신을 막지 않게
        print(f"보호예수 수집 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return {}
    for note in notes:
        print(f"  {note}")
    if not changed:
        print(f"  · lockup.json 변화 없음 — 종목 {len(payload.get('stocks') or {})}개")
        return payload
    if dry_run:
        print(f"  · (dry-run) lockup.json 은 쓰지 않음 — 종목 {len(payload.get('stocks') or {})}개")
        return payload
    write_lockup(path, payload)
    print(f"  · lockup.json 갱신 — 종목 {len(payload.get('stocks') or {})}개 · "
          f"일정 {len(payload.get('calendar') or [])}건")
    # 워크플로 YAML 의 `git add` 목록에 lockup.json 이 들어가지만, 그 YAML 이 아직 적용되지 않은
    # 저장소에서도 커밋에 빠지지 않게 Actions 실행에서는 직접 스테이징합니다(Pickle GitHub App 에
    # workflows 권한이 없어 워크플로 파일은 손으로 적용합니다).
    if os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run(["git", "-C", here, "add", "--", "lockup.json"],
                       check=False, capture_output=True)
    return payload



def merge_by_name(old_items: list, new_items: list, base_keys: list,
                  details: dict[str, dict]) -> tuple[list, list]:
    """종목명 기준 병합 — 기존 항목의 키 순서와 base_keys 밖 필드(정밀 보강)를 보존합니다.

    반환: (병합 목록, 새 일정에 없어서 뺀 기존 항목 목록)
    """
    old_by_name: dict[str, dict] = {}
    for it in old_items:
        name = it.get("name")
        if name:
            old_by_name.setdefault(name, it)
    merged: list = []
    for ni in new_items:
        old = old_by_name.pop(ni["name"], None)
        item = dict(old) if old else {"name": ni["name"]}
        extra = details.get(ni["name"], {})
        for key in base_keys:
            value = ni.get(key, "")
            if key == "market":
                value = value or extra.get("market", "") or item.get("market", "")
            if key == "refund":
                # 환불일: 상세 페이지(공휴일 반영) > 기존 값 > 마감+2영업일 추정
                value = extra.get("refund") or item.get("refund") or value
            item[key] = value
        code = extra.get("code") or item.get("code") or ""
        if code:
            item["code"] = code
        if ni.get("spac") or item.get("spac"):
            item["spac"] = True
        merged.append(item)
    return merged, list(old_by_name.values())


def build_subscribe(schedule: list, today: dt.date) -> list[dict]:
    """38 청약일정 표 → 전체 일정 탭의 청약 예정(마감 전 종목만, 시작일 순)."""
    items: list[dict] = []
    for s in schedule:
        end_iso = schedule_end(s)
        if not end_iso or end_iso < iso(today):
            continue
        items.append(
            {
                "name": s["name"],
                "start": schedule_start(s),
                "end": end_iso,
                "price": price_label(s["price_fixed"], s["price_band"]),
                "brokers": brokers_label(s["brokers"]),
                "market": "",
                "refund": iso(add_business_days(parse_iso(end_iso) or today, 2)),
                "spac": bool(re.search(r"스팩|리츠", s["name"])),
            }
        )
    items.sort(key=lambda it: (it.get("start") or "9999", it.get("name")))
    return items


def build_upcoming_listings(new_listings: list, today: dt.date) -> list[dict]:
    """신규상장 표 → 상장 예정(상장일이 오늘 뒤인 종목만, 상장일 순)."""
    items: list[dict] = []
    for row in new_listings:
        if not row.get("date") or row["date"] <= iso(today):
            continue
        price = f"확정 {row['ipoPrice']}원" if row.get("ipoPrice") not in ("", "-", None) else ""
        items.append(
            {
                "name": row["name"],
                "date": row["date"],
                "price": price,
                "brokers": "",
                "market": "",
            }
        )
    items.sort(key=lambda it: (it.get("date") or "9999", it.get("name")))
    return items


def build_next(subs: list, old_next: dict | None, today: dt.date) -> dict | None:
    """다음 청약 히어로 띠(ipo.next) — 아직 시작 안 한 종목 중 가장 이른 것(스팩은 뒤로)."""
    future = sorted(
        [it for it in subs if (it.get("start") or "") > iso(today)],
        key=lambda it: (it.get("start") or "", bool(it.get("spac")), it["name"]))
    pick = future[0] if future else (subs[0] if subs else None)
    if pick is None:
        return None
    start = parse_iso(pick.get("start"))
    end = parse_iso(pick.get("end"))
    others = [it["name"] for it in subs
              if it.get("start") == pick.get("start") and it["name"] != pick["name"]]
    values = {
        "name": pick["name"],
        "period": short_label(pick.get("start")) + ("" if start == end else "~" + short_label(pick.get("end"))),
        "price": pick.get("price", ""),
        "brokers": pick.get("brokers", ""),
        "memo": ("같은 날 " + ", ".join(others) + "도 청약") if others else "",
        "closeDate": pick.get("end", ""),
        "closeDateLabel": pick.get("end", "")[5:].replace("-", "/") if pick.get("end") else "",
        "closeNote": "예정",
        "ipoPrice": pick.get("price", ""),
        "refundDate": pick.get("refund", "")[5:].replace("-", "/") if pick.get("refund") else "",
    }
    manual = old_next or {}
    keep = bool(manual.get("name") == pick["name"])
    new: dict = {}
    for key in NEXT_ORDER:
        if key in values:
            new[key] = values[key]
        else:
            new[key] = manual.get(key, "") if keep else ""
    return new


def build_next_listing(lists: list, old: dict | None) -> dict | None:
    """다음 상장 히어로 띠(ipo.nextListing) — 가장 이른 상장 예정 종목."""
    if not lists:
        return None
    pick = lists[0]
    date = parse_iso(pick.get("date"))
    manual = old or {}
    keep = bool(manual.get("name") == pick["name"])
    new: dict = {}
    for key in NEXTLISTING_ORDER:
        if key == "name":
            new[key] = pick["name"]
        elif key == "period":
            new[key] = short_label(pick.get("date"))
        elif key == "price":
            new[key] = pick.get("price", "")
        elif key == "brokers":
            new[key] = pick.get("brokers", "") or (manual.get("brokers", "") if keep else "")
        elif key == "memo":
            new[key] = (WEEKDAY_KO[(date.weekday() + 1) % 7] + "요일 상장") if date else ""
    return new


# ---------------------------------------------------------------- 오늘 카드(히어로) 병합
# ipo.subscribe(오늘 청약) · ipo.listing(오늘 상장)은 원래 평일 07:30·16:05 루틴이 손으로 채우던
# 값입니다. 이제 GitHub Actions(평일 06:13·16:13)가 38 표로 기본값을 만들고, 사람이 채운 정밀
# 필드(minEqual·opinion·시초가·points 등)는 같은 종목이면 덮어쓰지 않고 그대로 남깁니다.
TODAY_SUB_SAME_DAY_KEYS = ["opinion", "expectedProRata", "proRata10Shares"]
TODAY_SUB_PRICE_DERIVED = ["minEqual", "minSubscription", "fullSubscription", "marketCap"]


def is_spac_name(name: str) -> bool:
    """"스팩"·"기업인수목적" — app.js isSpac 과 같은 규칙."""
    return bool(re.search(r"스팩|기업인수목적", str(name or "")))


def day_badge(start: dt.date | None, end: dt.date | None, today: dt.date) -> str:
    """청약 기간 중 오늘 위치 — app.js periodDay 와 같은 문구('1일차' · '2일차 · 마감' · '오늘 마감')."""
    if not start or not end:
        return ""
    if start == end:
        return "오늘 마감"
    day = (today - start).days + 1
    return f"{day}일차 · 마감" if today == end else f"{day}일차"


def won_cell(value) -> str:
    """"16,500" → "16,500원" (숫자 셀이 아니면 빈 문자열 — '-', '상장', '예정')."""
    text = str(value or "").strip().replace(",", "")
    if not re.fullmatch(r"\d+", text):
        return ""
    return f"{int(text):,}원"


def pct_cell(value) -> str:
    """"77.72%" → "+77.7%" · "-20%" → "-20.0%" (숫자가 아니면 빈 문자열)."""
    text = str(value or "").strip().replace("%", "").replace(" ", "")
    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", text):
        return ""
    return f"{float(text):+.1f}%"


def change_against(price_text: str, base_text: str) -> str:
    """현재가·공모가 문자열 → 공모가 대비 등락률("+6.1%")."""
    def num(text):
        digits = re.sub(r"[^0-9.]", "", str(text or ""))
        try:
            value = float(digits)
        except ValueError:
            return None
        return value if value > 0 else None

    price, base = num(price_text), num(base_text)
    if price is None or base is None:
        return ""
    return f"{((price / base) - 1) * 100:+.1f}%"


def short_day_pad(date: dt.date) -> str:
    """2026-12-07 → '12/07(월)' — 환불일·상장일 표기(기존 07:30 루틴과 같은 두 자리)."""
    return f"{date.month:02d}/{date.day:02d}(" + WEEKDAY_KO[(date.weekday() + 1) % 7] + ")"


def build_today_subscribe(schedule: list, today: dt.date) -> list[dict]:
    """38 청약일정 표 → ipo.subscribe(오늘 청약) 기본값 — 오늘 청약 기간에 걸린 종목만, 마감일 순."""
    items: list[dict] = []
    for row in schedule:
        start, end = parse_iso(schedule_start(row)), parse_iso(schedule_end(row))
        if not start or not end or start > today or end < today:
            continue
        fixed = str(row.get("price_fixed") or "").strip()
        band = str(row.get("price_band") or "").strip()
        if fixed not in ("", "-"):
            price, price_note = f"{fixed}원", "확정"
        elif band not in ("", "-"):
            price, price_note = f"희망 {band}원", "공모가 미확정"
        else:
            price, price_note = "", ""
        items.append({
            "name": row["name"],
            "market": "",
            "dayBadge": day_badge(start, end, today),
            "price": price,
            "priceNote": price_note,
            "period": short_day(start) + ("" if end == start else " ~ " + short_day(end)),
            "brokers": brokers_label(row.get("brokers") or ""),
            "refund": "",
            "listing": "",
            "closeDate": iso(end),
            "closeDateLabel": f"{end.month:02d}/{end.day:02d}",
            "closeNote": "",
            "ipoPrice": price,
            "refundDate": "",
            "listingDate": "",
        })
    items.sort(key=lambda it: (it.get("closeDate") or "", it.get("name") or ""))
    return items


def merge_today_subscribe(old_items: list | None, new_items: list[dict], today: dt.date,
                          same_day: bool, schedule_names: set) -> tuple[list, list[str]]:
    """오늘 청약 카드 병합 — 38 표 값은 자동으로, 사람이 채운 정밀 필드는 같은 종목이면 보존.

    반환: (병합 목록, 요약 문장 목록)
    """
    notes: list[str] = []
    old_by_name: dict[str, dict] = {}
    for it in old_items or []:
        if it.get("name"):
            old_by_name.setdefault(it["name"], it)

    merged: list = []
    for new in new_items:
        old = old_by_name.pop(new["name"], None) or {}
        item = dict(old)                      # 기존 키 순서 + 정밀 필드를 그대로 이어받는다
        item["name"] = new["name"]

        # 공모가가 희망가 → 확정가로 바뀌면 가격을 갈아 끼우고, 희망가 기준 금액은 지운다.
        old_price = str(item.get("price") or "")
        new_price = str(new.get("price") or "")
        price_changed = bool(
            new_price and (not old_price or (
                not new_price.startswith("희망") and old_price != new_price
                and old_price.startswith("희망"))))

        for key in ("market", "period", "brokers", "refund", "refundDate", "listing",
                    "listingDate", "closeDate", "closeDateLabel", "closeNote", "dayBadge"):
            value = new.get(key, "")
            if key == "market":
                # 업종 테마가 붙은 기존 표기("코스닥 · 오펜시브 보안")는 시장구분이 같으면 그대로 둔다.
                if value and str(item.get("market") or "").split(" · ")[0] != value.split(" · ")[0]:
                    item["market"] = value
                continue
            if value not in (None, ""):
                item[key] = value
            elif key not in item:
                item[key] = ""

        if price_changed:
            item["price"] = new_price
            item["ipoPrice"] = new.get("ipoPrice") or new_price
            if not item.get("priceNote") or str(item.get("priceNote")).startswith(("희망", "공모가 미확정")):
                item["priceNote"] = new.get("priceNote") or ""
            dropped = [key for key in TODAY_SUB_PRICE_DERIVED
                       if item.pop(key, None) not in (None, "", {}, [])]
            if dropped:
                notes.append(f"{new['name']}: 공모가 확정으로 {', '.join(dropped)} 비움 — 다시 확인 필요")
        if not item.get("ipoPrice"):
            item["ipoPrice"] = new.get("ipoPrice") or item.get("price") or ""
        if not same_day:
            # 어제 카드의 결론·경쟁률은 오늘 카드에 그대로 붙이지 않는다.
            for key in TODAY_SUB_SAME_DAY_KEYS:
                item.pop(key, None)
        merged.append(item)

    # 오늘 38 표에 없는 기존 카드 — 청약 기간이 남아 있으면 유지, 끝났으면 뺀다.
    for name, old in old_by_name.items():
        end = parse_iso(old.get("closeDate"))
        if end and end >= today:
            merged.append(old)
            notes.append(f"오늘 청약 유지(38 표에 없음): {name} ({old.get('period', '')})")
        elif end is not None or name in schedule_names:
            notes.append(f"오늘 청약에서 뺌: {name} (청약 마감)")
        else:
            notes.append(f"오늘 청약에서 뺌: {name} (기간 확인 불가)")
    return merged, notes


def build_today_listing(new_listings: list | None, today: dt.date) -> dict | None:
    """38 신규상장 표 → ipo.listing(오늘 상장) 기본값. 오늘 상장이 없으면 None."""
    rows = [r for r in (new_listings or []) if r.get("name") and r.get("date") == iso(today)]
    if not rows:
        return None
    row = sorted(rows, key=lambda r: str(r.get("name")))[0]
    ipo_price = won_cell(row.get("ipoPrice"))
    close_price = won_cell(row.get("close"))
    open_price = won_cell(row.get("open"))
    return {
        "hasListing": True,
        "name": row["name"],
        "date": iso(today),
        "brokers": "",
        "ipoPrice": ipo_price,
        "openPrice": open_price,
        "openChange": pct_cell(row.get("openChange")) if open_price else "",
        "closePrice": close_price,
        "closeChange": change_against(close_price, ipo_price),
    }


def merge_today_listing(old: dict | None, new: dict | None, same_day: bool,
                        hint: str = "") -> dict:
    """오늘 상장 카드 병합 — 같은 종목·같은 날이면 시세·메모를 보존, 다른 종목이면 새로 만든다."""
    old = old or {}
    if new is None:
        body = hint
        if same_day and str(old.get("body") or "").strip():
            body = str(old["body"]).strip()     # 오늘 채운 '다음 상장' 안내는 그대로
        return {"hasListing": False, "body": body} if body else {"hasListing": False}
    same_stock = (str(old.get("name") or "") == new["name"]
                  and str(old.get("date") or "") == new["date"])
    if not same_stock:
        # 상장 종목이 바뀌었으니 이전 종목의 시세·메모(points·유통·확약)는 버린다.
        return dict(new)
    item = dict(old)
    item.update({"hasListing": True, "name": new["name"], "date": new["date"]})
    item.pop("body", None)
    for key in ("ipoPrice", "brokers"):
        if new.get(key):
            item[key] = new[key]
    for key in ("openPrice", "openChange", "closePrice", "closeChange"):
        # 09:05 '시초가 보강' 액션(fetch_listing_price)이 채운 값이 있으면 그쪽을 남긴다.
        if not item.get(key) and new.get(key):
            item[key] = new[key]
    return item


def sync_today_cards(data: dict, schedule: list, new_listings: list | None, today: dt.date,
                     now: dt.datetime, subs: list | None = None, lists: list | None = None,
                     brokers_map: dict | None = None,
                     details: dict | None = None) -> tuple[bool, list[str]]:
    """data.json 의 오늘 날짜·오늘 청약(ipo.subscribe)·오늘 상장(ipo.listing)을 38 표로 갱신.

    · 기준일(ipo.date)이 이미 오늘인지는 '사람이 오늘 카드를 채워 두었는가'로 봅니다.
      오늘이면 정밀 필드를 보존하고, 아니면(어제 값) 새로 만듭니다.
    · new_listings 가 None 이면(신규상장 표 수집 실패) 오늘 상장 카드는 건드리지 않습니다.
    반환: (내용이 실제로 바뀌었는지, 요약 문장 목록)
    """
    notes: list[str] = []
    ipo = data.setdefault("ipo", {})
    same_day = str(ipo.get("date") or "") == iso(today)
    changed = False

    label = f"{today.year}년 {today.month}월 {today.day}일 {WEEKDAY_KO[(today.weekday() + 1) % 7]}요일"
    stamp = now.strftime("%H:%M")
    for key, value in (("date", iso(today)), ("dateLabel", label),
                       ("updatedAt", now.isoformat(timespec="seconds")),
                       ("updatedLabel", stamp)):
        if data.get(key) != value:
            data[key] = value
            changed = True
        if ipo.get(key) != value:
            ipo[key] = value
            changed = True
    draft_note = str(data.get("draftNote") or "")
    if draft_note:
        moved = re.sub(r"^공모주\s*\d{1,2}:\d{2}\s*기준", f"공모주 {stamp} 기준", draft_note)
        if moved != draft_note:
            data["draftNote"] = moved
            changed = True

    sub_by_name = {it["name"]: it for it in (subs or []) if it.get("name")}
    listing_dates = {it["name"]: it.get("date") for it in (lists or [])
                     if it.get("name") and it.get("date")}
    cancelled = {c.get("name") for c in (ipo.get("cancelled") or []) if c.get("name")}

    today_subs = [it for it in build_today_subscribe(schedule, today) if it["name"] not in cancelled]
    for it in today_subs:
        src = sub_by_name.get(it["name"]) or {}
        extra = (details or {}).get(it["name"]) or {}
        market = str(extra.get("market") or src.get("market") or "").split(" · ")[0].strip()
        if market:
            it["market"] = market + (" · 스팩(기업인수목적)" if is_spac_name(it["name"]) else "")
        refund = (parse_iso(src.get("refund")) or parse_iso(extra.get("refund"))
                  or add_business_days(parse_iso(it["closeDate"]), 2))
        if refund:
            it["refund"] = short_day_pad(refund)
            it["refundDate"] = f"{refund.month:02d}/{refund.day:02d}"
        listed = parse_iso(listing_dates.get(it["name"]))
        if listed and listed > today:
            it["listing"] = short_day_pad(listed) + " 예정"
            it["listingDate"] = f"{listed.month:02d}/{listed.day:02d}"

    schedule_names = {s["name"] for s in schedule if s.get("name")}
    old_subs = [it for it in (ipo.get("subscribe") or [])
                if it.get("name") not in cancelled]
    merged_subs, sub_notes = merge_today_subscribe(
        old_subs, today_subs, today, same_day, schedule_names)
    if json.dumps(old_subs, sort_keys=True, ensure_ascii=False) != json.dumps(
            merged_subs, sort_keys=True, ensure_ascii=False):
        changed = True
    ipo["subscribe"] = merged_subs
    notes.extend(sub_notes)
    notes.append("오늘 청약: " + (", ".join(it["name"] for it in merged_subs) or "없음"))

    old_listing = ipo.get("listing") or {}
    if new_listings is None:
        notes.append("신규상장 표를 못 읽어 오늘 상장 카드는 그대로 뒀습니다")
    else:
        hint = ""
        upcoming = next((it for it in (lists or []) if it.get("date")), None)
        if upcoming:
            when = parse_iso(upcoming["date"])
            if when:
                hint = "다음은 " + short_day(when) + " " + str(upcoming.get("name") or "")
        merged_listing = merge_today_listing(
            old_listing, build_today_listing(new_listings, today), same_day, hint)
        if merged_listing.get("hasListing"):
            if not merged_listing.get("brokers"):
                merged_listing["brokers"] = (brokers_map or {}).get(merged_listing["name"], "")
            extra = (details or {}).get(merged_listing["name"]) or {}
            for key in ("code", "market"):
                if extra.get(key) and not merged_listing.get(key):
                    merged_listing[key] = extra[key]
        if json.dumps(old_listing, sort_keys=True, ensure_ascii=False) != json.dumps(
                merged_listing, sort_keys=True, ensure_ascii=False):
            ipo["listing"] = merged_listing
            changed = True
        if merged_listing.get("hasListing"):
            notes.append("오늘 상장: " + str(merged_listing.get("name")))
        else:
            notes.append("오늘 상장 없음" + (f" ({merged_listing['body']})" if merged_listing.get("body") else ""))

    if not same_day:
        # 어제 종목의 영상 판단·한 줄 메모가 오늘 카드에 붙지 않게 걷어냅니다.
        today_names = {it["name"] for it in merged_subs}
        hanjan = ipo.get("hanjan") or {}
        items = [it for it in (hanjan.get("items") or []) if it.get("name") in today_names]
        if hanjan.get("items") and items != hanjan["items"]:
            hanjan["items"] = items
            changed = True
        for key in ("equal", "proportional", "video"):
            if hanjan.get(key) not in (None, "", [], {}):
                hanjan[key] = ""
                changed = True
        if not items and hanjan.get("note"):
            hanjan["note"] = ""
            changed = True
        gm = ipo.get("gongmorin") or {}
        gm_reset = False
        for key in ("verdict", "score", "note", "video"):
            if gm.get(key) not in (None, "", {}, []):
                gm[key] = ""
                gm_reset = True
        if isinstance(gm.get("live"), dict) and gm["live"].get("on"):
            gm["live"] = {**gm["live"], "on": False}
            gm_reset = True
        if gm_reset:
            changed = True
            notes.append("지난 종목의 공주 판단·메모를 비웠습니다 — 07:30 루틴이 새로 채웁니다")

    return changed, notes


def sync_ipo_data(data: dict, schedule: list, new_listings: list | None, link_nos: dict,
                  today: dt.date, now: dt.datetime | None = None,
                  fetch_detail_fn=None) -> tuple[bool, list[str]]:
    """data.json 의 오늘 카드 · ipo.upcoming · ipo.next · ipo.nextListing 을 38 최신 표로 병합.

    new_listings 가 None 이면 신규상장 표를 못 읽은 것이라 상장 관련 값은 건드리지 않습니다.
    반환: (내용이 실제로 바뀌었는지, 요약 문장 목록)
    """
    notes: list[str] = []
    now = now or dt.datetime.now(KST)
    fetch_detail_fn = fetch_detail_fn or fetch_detail
    ipo = data.setdefault("ipo", {})
    up = ipo.setdefault("upcoming", {})

    brokers_map = {s["name"]: brokers_label(s["brokers"]) for s in schedule if s.get("brokers")}

    sub_items = build_subscribe(schedule, today)

    # 철회(ipo.cancelled)된 종목은 38 표에 잠시 남아 있어도 다시 넣지 않습니다.
    # (예: 케이엠에프 — 2026-11-23 철회신고서 제출 후에도 38 청약일정 표에는 며칠 더 남음.
    #  다시 추적하려면 ipo.cancelled 에서 그 항목을 지우면 됩니다.)
    cancelled_names = {c.get("name") for c in (ipo.get("cancelled") or []) if c.get("name")}
    if cancelled_names:
        sub_items = [it for it in sub_items if it["name"] not in cancelled_names]

    old_subs = up.get("subscribe") or []
    old_lists = up.get("listing") or []

    # 새 종목(기존에 없던 이름)만 상세 페이지를 한 번 더 읽어 시장구분·종목코드·환불일을 채웁니다.
    # 오늘 카드에 바로 올라올 종목(오늘 청약·오늘 상장)도 같은 상세를 써서 HTTP를 아낍니다.
    detail_names = [it["name"] for it in sub_items]
    detail_names += [it["name"] for it in (new_listings or []) if it.get("date") == iso(today)]
    known = ({it.get("name") for it in old_subs} | {it.get("name") for it in old_lists}
             | {it.get("name") for it in (ipo.get("subscribe") or [])})
    have_code = {it.get("name") for it in list(old_subs) + list(old_lists)
                 + list(ipo.get("subscribe") or []) + [ipo.get("listing") or {}]
                 if it.get("name") and it.get("code")}
    details: dict[str, dict] = {}
    for name in detail_names:
        if not name or name in details:
            continue
        # 이미 아는 종목이라도 종목코드가 없으면 한 번 더 읽는다(09:05 시초가 보강이 코드를 쓴다).
        if name in known and name in have_code:
            continue
        details[name] = fetch_detail_fn(link_nos.get(name, ""))
        if fetch_detail_fn is fetch_detail:     # 38 서버를 배려하는 간격(테스트에서는 생략)
            time.sleep(0.4)

    subs, dropped_subs = merge_by_name(
        old_subs, sub_items,
        ["name", "start", "end", "price", "brokers", "market", "refund"], details)
    for it in subs:
        if not it.get("brokers"):
            it["brokers"] = brokers_map.get(it["name"], "")

    if new_listings is None:
        lists, dropped_lists = list(old_lists), []
    else:
        lists, dropped_lists = merge_by_name(
            old_lists, build_upcoming_listings(new_listings, today),
            ["name", "date", "price", "brokers", "market"], details)
        for it in lists:
            if not it.get("brokers"):
                it["brokers"] = brokers_map.get(it["name"], "")

    for it in dropped_subs:
        notes.append(f"청약 예정에서 뺌: {it['name']} (마감·표에서 제외)")
    for it in dropped_lists:
        notes.append(f"상장 예정에서 뺌: {it['name']} (상장일 지남)")
    for it in sub_items:
        if it["name"] not in {x.get("name") for x in old_subs}:
            notes.append(f"청약 예정에 추가: {it['name']} ({it['start']}~{it['end']}, {it['price']})")
    # 최소 청약 주수를 못 채운 종목 — 화면은 10주 추정으로 그리므로, 증권신고서 확인이 필요하다고 알립니다
    for it in subs:
        if not (isinstance(it.get("minShares"), (int, float)) and it.get("minShares") > 0):
            notes.append(f"minShares 미확인(10주 추정): {it['name']} — 증권신고서 최소 청약 주수 확인 필요")
    for it in lists:
        if it["name"] not in {x.get("name") for x in old_lists}:
            notes.append(f"상장 예정에 추가: {it['name']} ({it['date']}, {it['price']})")

    starts = [parse_iso(it.get("start")) for it in subs]
    ends = [parse_iso(it.get("end")) for it in subs]
    first = min([d for d in starts if d], default=None)
    last = max([d for d in ends if d], default=None)

    before = json.dumps(up, sort_keys=True, ensure_ascii=False)
    up["asOf"] = iso(today)
    up["windowLabel"] = (short_day(first) + " ~ " + short_day(last)) if first and last else ""
    up["subscribe"] = subs
    up["listing"] = lists
    if not up.get("source"):
        up["source"] = {"label": SCHEDULE_SOURCE, "url": SCHEDULE_URL}
    if not up.get("sourceNote"):
        up["sourceNote"] = "청약 일정은 38커뮤니케이션 공모주 청약일정, 상장 일정은 38커뮤니케이션 신규상장 일정 기준이에요."
    changed = before != json.dumps(up, sort_keys=True, ensure_ascii=False)

    old_next = ipo.get("next") or {}
    new_next = build_next(subs, old_next, today)
    if new_next is not None:
        if new_next.get("name") != old_next.get("name"):
            notes.append(f"다음 청약 변경: {old_next.get('name', '(없음)')} → {new_next['name']}")
        changed = (json.dumps(old_next, sort_keys=True, ensure_ascii=False)
                   != json.dumps(new_next, sort_keys=True, ensure_ascii=False)) or changed
        ipo["next"] = new_next

    old_nl = ipo.get("nextListing") or {}
    new_nl = build_next_listing(lists, old_nl)
    if new_nl is not None:
        if new_nl.get("name") != old_nl.get("name"):
            notes.append(f"다음 상장 변경: {old_nl.get('name', '(없음)')} → {new_nl['name']}")
        changed = (json.dumps(old_nl, sort_keys=True, ensure_ascii=False)
                   != json.dumps(new_nl, sort_keys=True, ensure_ascii=False)) or changed
        ipo["nextListing"] = new_nl

    # 오늘 날짜 · 오늘 청약(ipo.subscribe) · 오늘 상장(ipo.listing)
    today_changed, today_notes = sync_today_cards(
        data, schedule, new_listings, today, now,
        subs=subs, lists=lists, brokers_map=brokers_map, details=details)
    changed = changed or today_changed
    notes.extend(today_notes)

    return changed, notes


def touch_sitemap_lastmod(here: str, day: str) -> bool:
    """sitemap.xml 의 <lastmod> 를 수집일(day, YYYY-MM-DD)로 맞춥니다.

    화면 내용이 바뀔 때만 부르므로 lastmod 가 실제 갱신일과 어긋나지 않습니다.
    (파일이 없거나 바꿀 것이 없으면 False)
    """
    path = os.path.join(here, "sitemap.xml")
    try:
        with open(path, encoding="utf-8") as fp:
            body = fp.read()
    except FileNotFoundError:
        return False
    new = re.sub(r"<lastmod>\d{4}-\d{2}-\d{2}</lastmod>", f"<lastmod>{day}</lastmod>", body, count=1)
    if new == body:
        if "<lastmod>" not in body:
            new = body.replace("</loc>", f"</loc>\n    <lastmod>{day}</lastmod>", 1)
        if new == body:
            return False
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(new)
    return True


def regenerate_ipo_pages(here: str) -> dict:
    """generate_ipo_pages.py 로 종목별 SEO 페이지(ipo/)와 sitemap.xml 을 다시 만듭니다.

    페이지 생성은 별도 워크플로 단계가 아니라 이 수집 실행 안에서 일어납니다(같은 상세 HTML·data.json
    을 쓰고, 워크플로 YAML 은 손으로 적용하기 때문). Actions 실행에서는 새로 쓴 페이지를 직접 스테이징합니다.
    """
    try:
        from generate_ipo_pages import generate as generate_pages

        stats = generate_pages(
            os.path.join(here, "data.json"),
            os.path.join(here, "ipo"),
            os.path.join(here, "sitemap.xml"),
            os.path.join(here, "insights.json"),
        )
    except Exception as exc:  # noqa: BLE001 - 페이지 생성 실패가 피드·일정 갱신을 막지 않게
        print(f"종목별 페이지 생성 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return {}
    if (stats.get("written") or stats.get("sitemap")) and os.environ.get("GITHUB_ACTIONS") == "true":
        subprocess.run(["git", "-C", here, "add", "--", "ipo", "sitemap.xml"],
                       check=False, capture_output=True)
    return stats


def regenerate_home_prerender(here: str) -> dict:
    """index.html 정적 프리렌더(scripts/prerender_index.py) — 종목 페이지를 다시 만든 다음 같은
    data.json·insights.json 으로 홈 첫 화면도 채웁니다(빈 JS 셸 방지).

    종목 페이지와 같은 이유로 워크플로 YAML 대신 이 실행 안에서 돌리고, Actions 에서는
    바뀐 index.html 을 직접 스테이징합니다(커밋 단계의 git add 목록에 없어도 포함되게).
    """
    try:
        from prerender_index import prerender

        stats = prerender(here)
    except Exception as exc:  # noqa: BLE001 - 프리렌더 실패가 피드·일정 갱신을 막지 않게
        print(f"홈 프리렌더 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return {}
    if stats.get("changed"):
        print(f"홈 프리렌더: {stats.get('date')} 기준 본문 {stats.get('chars')}자 · 내부 링크 "
              f"{stats.get('links')}개 (index.html 갱신)")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            subprocess.run(["git", "-C", here, "add", "--", "index.html"],
                           check=False, capture_output=True)
    elif not stats.get("ok"):
        print("홈 프리렌더: index.html 표식을 찾지 못했습니다.", file=sys.stderr)
    return stats


def regenerate_banner(here: str) -> bool:
    """generate_banner.py 로 banner.png 를 다시 만듭니다 (성공하면 True)."""
    script = os.path.join(here, "scripts", "generate_banner.py")
    try:
        proc = subprocess.run(
            [sys.executable, script], capture_output=True, text=True, timeout=120)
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


# ---------------------------------------------------------------- main
def main() -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(here, "feeds.json"))
    ap.add_argument("--data", default=os.path.join(here, "data.json"), help="--sync-data 대상 data.json 경로")
    ap.add_argument("--sync-data", action="store_true",
                    help="data.json 의 오늘 날짜·오늘 청약·오늘 상장 + ipo.upcoming·ipo.next·ipo.nextListing 을 38 최신 표로 병합 갱신")
    ap.add_argument("--no-banner", action="store_true", help="--sync-data 로 data.json 을 고친 뒤에도 banner.png 를 다시 만들지 않음")
    ap.add_argument("--insights", action="store_true", help="수집한 YouTube 영상으로 insights.json 갱신")
    ap.add_argument("--no-enrich", action="store_true",
                    help="38 상세 페이지로 빈 상세 필드(확약률·유통물량·주관사·최소청약주수)를 채우지 않음")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    now = dt.datetime.now(KST)
    problems: list[str] = []

    channels = []
    insight_channels = []
    feed_channel_ids = {channel["channel_id"] for channel in CHANNELS}
    sources = CHANNELS + INSIGHT_CHANNELS if args.insights else CHANNELS
    insight_ids = {channel["channel_id"] for channel in INSIGHT_CHANNELS}
    for channel in sources:
        try:
            data = youtube_videos(
                channel,
                limit=15 if args.insights else 5,
                with_description=args.insights and channel["channel_id"] in insight_ids,
            )
            if args.insights:
                insight_channels.append({**data, "insightKeywords": channel.get("insight_keywords") or []})
            if data["channelId"] in feed_channel_ids:
                channels.append({**data, "videos": data["videos"][:5]})
            latest = data.get("latest") or {}
            print(f"  · {channel['name']}: 최신 '{latest.get('title', '(없음)')[:60]}' ({latest.get('published', '')})")
        except Exception as exc:  # noqa: BLE001 - 한 채널 실패가 전체를 막지 않게
            problems.append(f"{channel['name']} RSS 실패: {exc}")
            print(f"  ! {channel['name']} RSS 실패: {exc}", file=sys.stderr)

    try:
        sched_html = decode_kr(http(SCHEDULE_URL))
        parsed = parse_38(sched_html)
        schedule_ok = True
        full_schedule = parsed["schedule"]      # 마감 종목까지 포함(주관사 매칭용)
        print(f"  · 38커뮤니케이션: 청약일정 {len(parsed['schedule'])}건, 신규상장 {len(parsed['listings'])}건")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"38커뮤니케이션 실패: {exc}")
        parsed = {"schedule": [], "listings": []}
        schedule_ok = False
        print(f"  ! 38커뮤니케이션 실패: {exc}", file=sys.stderr)

    link_nos: dict[str, str] = {}
    nw_listings: list[dict] | None = None      # None = 표를 못 읽음(상장 관련 값은 그대로 둠)
    if schedule_ok and args.sync_data:
        try:
            nw_html = decode_kr(http(NEW_LISTING_URL))
            nw_listings = parse_new_listings(nw_html)
            link_nos = detail_nos(nw_html)
            # 청약일정 표(?o=k)에도 상세 링크가 있습니다 — 상장 전(청약 예정) 종목의 보호예수
            # 표를 읽으려면 이 번호가 필요합니다. 신규상장 표에 이미 있으면 그쪽을 씁니다.
            if schedule_ok:
                for name, no in detail_nos(sched_html).items():
                    link_nos.setdefault(name, no)
            print(f"  · 신규상장 표(?o=nw): {len(nw_listings)}건")
        except Exception as exc:  # noqa: BLE001 — 표를 못 읽으면 상장 예정은 기존 값 유지
            nw_listings = None
            problems.append(f"38 신규상장 표 실패: {exc}")
            print(f"  ! 신규상장 표(?o=nw) 실패: {exc}", file=sys.stderr)

    # ------------------------------------------------ 시장 온도계 (market.json)
    # 38 신규상장 표와 지수만으로 만드는 별도 파일 — 영상 인사이트 파이프라인과 분리한다.
    # 실패해도 피드·일정 갱신을 막지 않는다.
    if not args.dry_run:
        try:
            from fetch_market import build_market, write_market

            market_path = os.path.join(here, "market.json")
            try:
                with open(market_path, encoding="utf-8") as saved:
                    previous_market = json.load(saved)
            except (OSError, ValueError):
                previous_market = {}
            market = build_market(previous_market, nw_listings or [], now)
            if write_market(market_path, market):
                # 워크플로 YAML 의 `git add` 목록에 market.json 이 들어가지만, 그 YAML 이 아직
                # 적용되지 않은 저장소에서도 커밋에 빠지지 않게 Actions 실행에서는 직접 스테이징합니다.
                if os.environ.get("GITHUB_ACTIONS") == "true":
                    subprocess.run(["git", "-C", here, "add", "--", "market.json"],
                                   check=False, capture_output=True)
                stats = market["stats"][market["basis"]]
                print(f"  · market.json 갱신 — {market['temperature']} "
                      f"({market['basis']}, {stats['n']}건)")
            else:
                stats = market["stats"][market["basis"]]
                print(f"  · market.json 변화 없음 — {market['temperature']} "
                      f"({market['basis']}, {stats['n']}건 · 지수 {market['indexOk']})")
        except Exception as exc:  # 시장 온도계 실패가 피드·일정 갱신을 막지 않게
            print(f"시장 온도계 갱신 실패: {type(exc).__name__}: {exc}", file=sys.stderr)

    if insight_channels and not args.dry_run:
        try:
            from update_insights import update_insights

            week_ids = {video["videoId"] for channel in insight_channels for video in channel["videos"]}
            insights_path = os.path.join(here, "insights.json")
            try:
                # 이미 저장된 영상도 길이·LIVE 여부를 다시 확인해 규칙에 맞게 정리한다.
                with open(insights_path, encoding="utf-8") as saved:
                    week_ids |= set(json.load(saved).get("videos", {}))
            except (OSError, ValueError):
                pass
            durations, live_ids = youtube_video_details(sorted(week_ids))
            update_insights(insight_channels, now, insights_path,
                            lambda ids: {video_id: durations[video_id] for video_id in ids if video_id in durations},
                            live_ids)
        except Exception as exc:  # 인사이트 오류가 기존 피드 갱신을 막지 않게 한다.
            print(f"인사이트 갱신 실패: {type(exc).__name__}", file=sys.stderr)

    # ------------------------------------------------ 네이버 블로그 4곳 (insights.json posts)
    # 영상과 별개 파일이 아니라 같은 insights.json 의 posts 에 담고, 실패해도 피드 갱신은 계속한다.
    if not args.dry_run:
        try:
            from update_blog_posts import collect

            added = collect(now, os.path.join(here, "insights.json"))
            print(f"  · 인사이트 블로그 글: 새 글 {added}개")
            if added:
                # 새 글은 영상 수집 뒤에 들어오므로, 오늘·최근 7일 종합 요약에 한 번 더 반영한다.
                from update_insights import refresh_insights_file

                if refresh_insights_file(os.path.join(here, "insights.json"), now):
                    print("  · 종합 요약(오늘·최근 7일)에 새 블로그 글 반영")
        except Exception as exc:  # noqa: BLE001 - 블로그 수집 실패가 영상·일정 갱신을 막지 않게
            print(f"블로그 글 갱신 실패: {type(exc).__name__}: {exc}", file=sys.stderr)

    if not channels and not parsed["schedule"]:
        print("수집된 내용이 없습니다. feeds.json 을 쓰지 않습니다.", file=sys.stderr)
        return 1

    days_ago = now.date() - dt.timedelta(days=1)
    upcoming = [s for s in parsed["schedule"] if (schedule_end(s) or "9999-12-31") >= days_ago.isoformat()]
    parsed["schedule"] = upcoming

    feeds = {
        "updated_at": now.isoformat(timespec="seconds"),
        "channels": channels,
        "schedule": {"source": SCHEDULE_SOURCE, "url": SCHEDULE_URL, "items": parsed["schedule"]},
        "listings": parsed["listings"],
    }

    previous: dict = {}
    if os.path.exists(args.out):
        try:
            with open(args.out, encoding="utf-8") as fp:
                previous = json.load(fp)
        except json.JSONDecodeError:
            previous = {}

    old_videos = {
        v["videoId"]
        for ch in previous.get("channels", [])
        for v in (ch.get("videos") or [])
        if v.get("videoId")
    }
    old_names = {s.get("name") for s in (previous.get("schedule") or {}).get("items", [])}
    first_run = not previous

    new_videos = [
        (ch["name"], v) for ch in channels for v in ch["videos"] if v["videoId"] not in old_videos
    ]
    new_schedule = [s for s in parsed["schedule"] if s.get("name") not in old_names]
    new_listings = [l for l in parsed["listings"] if l.get("name") not in {o.get("name") for o in previous.get("listings", [])}]

    print("\n== 새 소식 ==" + (" (첫 수집 — 앞으로의 일정만 표시)" if first_run else ""))
    if new_videos:
        for channel_name, video in (new_videos if not first_run else new_videos[:2]):
            print(f"  [영상] {channel_name} — {video['title']} ({video['published'][:10]})\n         {video['url']}")
        if first_run and len(new_videos) > 2:
            print(f"  … 그 밖 {len(new_videos) - 2}개 영상은 feeds.json 에 저장")
    else:
        print("  새 영상: 없음 (이미 수집한 영상뿐)")
    if new_schedule:
        for item in new_schedule[:10]:
            price = item["price_fixed"] if item["price_fixed"] not in ("", "-") else item["price_band"]
            print(f"  [일정] {item['name']} | 청약 {item['period']} | {price} | {item['brokers']}")
        if len(new_schedule) > 10:
            print(f"  … 그 밖 {len(new_schedule) - 10}건은 feeds.json 에 저장")
    else:
        print("  새 청약일정: 없음")
    if new_listings:
        for item in new_listings[:6]:
            print(f"  [상장] {item['date']} {item['name']}")

    if problems:
        print(f"\n경고 {len(problems)}건: " + " / ".join(problems), file=sys.stderr)

    # ------------------------------------------------ data.json 병합 (--sync-data)
    if args.sync_data:
        if not schedule_ok or not parsed["schedule"]:
            print("\n38 청약일정을 못 읽어 data.json 병합을 건너뜁니다 (기존 값 유지).", file=sys.stderr)
        else:
            try:
                with open(args.data, encoding="utf-8") as fp:
                    data = json.load(fp)
            except FileNotFoundError:
                print(f"\n{args.data} 이(가) 없어 data.json 병합을 건너뜁니다.", file=sys.stderr)
                data = None
            except json.JSONDecodeError as exc:
                print(f"\n{args.data} JSON 파싱 실패({exc}) — 병합을 건너뜁니다.", file=sys.stderr)
                data = None
            if data is not None:
                changed, notes = sync_ipo_data(data, full_schedule, nw_listings, link_nos,
                                               now.date(), now=now,
                                               fetch_detail_fn=fetch_detail_shared)
                # 오늘 청약·다음 청약·전체 일정·오늘 상장의 빈 상세 필드(확약률·유통물량·
                # 주관사·최소청약주수)를 38 상세 페이지로 보강합니다. 이미 채워진 값은 그대로 둡니다.
                enrich_notes: list[str] = []
                if not args.no_enrich:
                    enriched, enrich_notes = enrich_specs(data, link_nos)
                    changed = changed or enriched
                if notes:
                    print("\n== data.json 병합 ==")
                    for note in notes:
                        print(f"  {note}")
                if enrich_notes:
                    print("\n== 상세 스펙 보강 ==")
                    for note in enrich_notes:
                        print(f"  {note}")
                if not changed:
                    print("\ndata.json 바뀐 내용 없음 — 쓰지 않습니다.")
                elif args.dry_run:
                    print("\n--dry-run: data.json 을 쓰지 않았습니다 (banner.png 도 그대로).")
                else:
                    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
                    with open(args.data, "w", encoding="utf-8") as fp:
                        fp.write(payload)
                    print(f"\n저장: {args.data} (전체 일정 {len(data['ipo']['upcoming']['subscribe'])}건 · 상장 예정 {len(data['ipo']['upcoming']['listing'])}건)")
                    if touch_sitemap_lastmod(here, now.strftime("%Y-%m-%d")):
                        print("sitemap.xml lastmod 갱신")
                    if args.no_banner:
                        print("banner.png 는 --no-banner 로 그대로 뒀습니다.")
                    else:
                        regenerate_banner(here)

                # ------------------------------------------------ 보호예수 해제 캘린더 (lockup.json)
                # 상세 페이지 HTML 은 위 sync_ipo_data 와 공유합니다(한 번만 요청).
                # 실패해도 feeds·data·banner·종목 페이지 갱신은 계속합니다.
                print("\n== 보호예수 해제 일정 ==")
                sync_lockup(here, data, link_nos, now, dry_run=args.dry_run,
                            recent=nw_listings)

    # ------------------------------------------------ 종목별 SEO 페이지(ipo/) + sitemap.xml
    # data.json·insights.json 이 같으면 페이지도 그대로입니다(바이트 동일 — 커밋 없음).
    if not args.dry_run:
        regenerate_ipo_pages(here)

    # ------------------------------------------------ 홈(index.html) 정적 프리렌더
    # 위에서 갱신한 data.json·insights.json 으로 홈 첫 화면(오늘 청약·상장·다음 주 일정·인사이트
    # 요약)을 정적 HTML 로 다시 채웁니다. 값이 같으면 파일을 쓰지 않습니다(커밋 없음).
    if not args.dry_run:
        regenerate_home_prerender(here)

    if args.dry_run:
        print("\n--dry-run: 파일을 쓰지 않았습니다.")
        return 0

    payload = json.dumps(feeds, ensure_ascii=False, indent=1) + "\n"
    if previous:
        prev_body = {k: v for k, v in previous.items() if k != "updated_at"}
        new_body = {k: v for k, v in feeds.items() if k != "updated_at"}
        if json.dumps(prev_body, sort_keys=True, ensure_ascii=False) == json.dumps(
            new_body, sort_keys=True, ensure_ascii=False
        ):
            print("\n바뀐 내용 없음 — feeds.json 을 쓰지 않습니다.")
            return 0
    with open(args.out, "w", encoding="utf-8") as fp:
        fp.write(payload)
    print(f"\n저장: {args.out} (새 영상 {len(new_videos)}건, 새 일정 {len(new_schedule)}건)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
