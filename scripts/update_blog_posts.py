"""재테크의 여왕 슈엔슈 네이버 블로그 글을 인사이트 탭(insights.json)에 붙입니다.

가져오는 것
  네이버 블로그 RSS(https://rss.blog.naver.com/xuenxu.xml)의 최근 글

남기는 것
  제목·본문에 `공모주`·`청약`이 있는 최근 7일 글만. ELS·국채처럼 다른 상품 안내 글과
  시황 일기(따끈한 경제소식)에 한 줄 섞인 공모주 언급은 뺍니다. 공모주 카테고리 글은
  본문에 키워드가 없어도(증권발행실적보고서·상장 후기 등) 그대로 넣습니다.

저장 형태 (insights.json)
  "blog": {"name": …, "url": …, "rss": …, "updatedAt": …}
  "posts": {<글 번호>: {"title", "url", "category", "published",
                        "collectedAt", "summary": [문장 3개], "summarySource"}}

  요약은 GEMINI_API_KEY 가 있으면 글 본문으로 3문장을 만들고("post"), 없으면 본문에서
  정보가 담긴 문장을 골라 씁니다("description"). 이미 저장된 요약은 다시 만들지 않습니다.

사용법
  python3 scripts/update_blog_posts.py [--path insights.json] [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

BLOG_NAME = "재테크의 여왕 슈엔슈"
BLOG_URL = "https://blog.naver.com/xuenxu"
BLOG_RSS = "https://rss.blog.naver.com/xuenxu.xml"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

KST = dt.timezone(dt.timedelta(hours=9))
KEYWORDS = ("공모주", "청약")
# 공모주·청약이 아니라 다른 상품 안내 글 (ELS·개인투자용 국채)
TITLE_BLOCK = ("ELS", "국채")
# 종일 시황 일기 — 본문에 공모주 언급이 한 줄 섞여도 인사이트로 보내지 않습니다.
MARKET_DIARY_CATEGORIES = ("따끈한 경제소식", "재테크 뉴스")
# 요약에 넣지 않는, 정보가 아닌 문장
NOISE_SENTENCE = ("안녕하세요", "벌써", "아래 링크", "관련 기사", "클릭", "ㅋㅋ", "ㅎㅎ", "감사합니다")

POST_ID = re.compile(r"(\d{6,})")
WEEK = dt.timedelta(days=7)
DAY = dt.timedelta(days=1)
KEEP_DAYS = 14            # 저장은 7일 표시분보다 넉넉히 두고 이 기간이 지나면 지웁니다
MAX_SUMMARY_CHARS = 160   # 요약 한 문장 길이 상한
MAX_GEMINI_PER_RUN = 4    # 한 실행에서 AI로 요약하는 새 글 수


# ---------------------------------------------------------------- RSS
def strip_html(value: str) -> str:
    """설명란 HTML 을 한 줄 텍스트로. 줄바꿈·태그·엔티티를 지웁니다."""
    text = re.sub(r"(?i)<br\s*/?>", " ", value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def iso_published(value: str) -> str:
    """RFC 822 pubDate → KST ISO 8601. 읽지 못하면 빈 문자열."""
    try:
        parsed = email.utils.parsedate_to_datetime((value or "").strip())
    except (TypeError, ValueError):
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(KST).isoformat(timespec="seconds")


def blog_feed(raw: bytes | str) -> dict:
    """블로그 RSS 를 글 목록으로. 글 주소는 추적 파라미터를 뗀 원문 주소로 둡니다."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    root = ET.fromstring(text.lstrip("\ufeff").strip())
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS 에 channel 이 없습니다.")
    posts = []
    for item in channel.findall("item"):
        link = re.sub(r"[?#].*$", "", (item.findtext("link") or "").strip())
        title = strip_html(item.findtext("title") or "")
        match = POST_ID.search(link)
        published = iso_published(item.findtext("pubDate") or "")
        if not match or not title or not published:
            continue
        posts.append({
            "id": match.group(1),
            "title": title,
            "url": link,
            "category": strip_html(item.findtext("category") or ""),
            "published": published,
            "text": strip_html(item.findtext("description") or ""),
        })
    name = strip_html(channel.findtext("title") or "") or BLOG_NAME
    return {"name": name, "posts": posts}


def is_ipo_post(post: dict) -> bool:
    """공모주·청약 글인지 판단합니다.

    - 제목에 ELS·국채 → 다른 상품 안내 글이라 뺍니다.
    - 공모주 카테고리(공모주(IPO)/실권주 정보·공모주(IPO)매도) → 본문 키워드가 없어도 넣습니다.
    - 제목에 키워드 → 넣습니다.
    - 시황 일기 카테고리 → 본문 한 줄 언급은 뺍니다.
    - 그 밖에는 본문에 키워드가 있을 때만 넣습니다(재테크 일정 글 등).
    """
    title, category, body = post.get("title", ""), post.get("category", ""), post.get("text", "")
    if any(word in title for word in TITLE_BLOCK):
        return False
    if any(word in category for word in KEYWORDS):
        return True
    if any(word in title for word in KEYWORDS):
        return True
    if category in MARKET_DIARY_CATEGORIES:
        return False
    return any(word in body for word in KEYWORDS)


def ipo_posts(posts: list[dict]) -> list[dict]:
    return [post for post in posts if is_ipo_post(post)]


# ---------------------------------------------------------------- 요약
def description_summary(post: dict, limit: int = 3) -> dict | None:
    """본문에서 정보가 담긴 문장을 골라 요약합니다(AI 없이)."""
    sentences = re.split(r"(?<=[.!?])\s+", post.get("text", ""))
    picked = []
    for sentence in sentences:
        sentence = " ".join(sentence.split())
        if len(sentence) < 20 or sentence in NOISE_SENTENCE:
            continue
        if any(word in sentence for word in NOISE_SENTENCE):
            continue
        if len(sentence) > MAX_SUMMARY_CHARS:
            sentence = sentence[:MAX_SUMMARY_CHARS].rstrip(" ,·-") + "…"
        picked.append(sentence)
        if len(picked) >= limit:
            break
    if not picked:
        return None
    return {"summary": picked, "summarySource": "description"}


def gemini_summary(key: str, post: dict) -> dict | None:
    """글 본문으로 3문장 요약을 만듭니다. 근거가 없으면 None."""
    from update_insights import ask

    response = ask(
        key,
        "블로그 글의 핵심을 한국어 3문장으로 요약하세요. 글에 실제로 나온 내용만 쓰고, "
        "제목·카테고리는 맥락으로만 사용하세요. 근거가 부족하면 {\"summary\":null} 을 반환하세요. "
        "근거가 있으면 summary(문장 3개 배열)를 반환하세요.",
        {"title": post.get("title", ""), "category": post.get("category", ""),
         "body": post.get("text", "")[:6000]},
    )
    lines = response.get("summary")
    if lines is None:
        return None
    if not isinstance(lines, list) or len(lines) != 3:
        raise ValueError("잘못된 블로그 요약 형식")
    cleaned = [" ".join(str(line).split())[:MAX_SUMMARY_CHARS * 2] for line in lines]
    if not all(cleaned):
        raise ValueError("빈 블로그 요약 문장")
    return {"summary": cleaned, "summarySource": "post"}


def summary_writer(key: str | None = None):
    """요약 함수 — 키가 없거나 AI 가 실패하면 본문 문장 고르기로 넘어갑니다."""
    state = {"budget": MAX_GEMINI_PER_RUN if key else 0, "quota": False}

    def summarize(post: dict) -> dict | None:
        if state["budget"] > 0 and not state["quota"]:
            state["budget"] -= 1
            try:
                result = gemini_summary(key, post)
            except Exception as exc:  # noqa: BLE001 - 한 글 실패가 나머지를 막지 않게
                if type(exc).__name__ == "GeminiQuotaExceeded":
                    state["quota"] = True
                print(f"블로그 요약 {post['id']}: {type(exc).__name__}", file=sys.stderr)
            else:
                if result:
                    return result
        return description_summary(post)

    return summarize


# ---------------------------------------------------------------- 저장
def update_posts(feed: dict, now: dt.datetime, path, summarize=None) -> int:
    """insights.json 의 posts·blog 를 갱신하고 새로 들어온 글 수를 돌려줍니다."""
    path = Path(path)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = dict(previous)
    saved = {post_id: dict(post) for post_id, post in (previous.get("posts") or {}).items()}
    before = json.dumps(saved, ensure_ascii=False, sort_keys=True)

    for post in ipo_posts(feed.get("posts") or []):
        published = timestamp(post.get("published"))
        if not published or not now - WEEK <= published <= now + DAY:
            continue
        entry = saved.get(post["id"]) or {}
        if not entry.get("summary") and summarize:
            try:
                result = summarize(post)
            except Exception as exc:  # noqa: BLE001
                print(f"블로그 요약 {post['id']}: {type(exc).__name__}", file=sys.stderr)
                result = None
            if result:
                entry.update(result)
        entry.update({
            "title": post["title"],
            "url": post["url"],
            "category": post["category"],
            "published": post["published"],
            "collectedAt": entry.get("collectedAt") or now.isoformat(timespec="seconds"),
        })
        saved[post["id"]] = entry

    # 표시는 7일이지만 저장은 KEEP_DAYS 까지 — 수집이 며칠 비어도 글이 사라지지 않게
    cutoff = now - dt.timedelta(days=KEEP_DAYS)
    for post_id in [key for key, post in saved.items()
                    if not (timestamp(post.get("published")) and timestamp(post["published"]) >= cutoff)]:
        del saved[post_id]

    new_posts = len(set(saved) - set(previous.get("posts") or {}))
    data["posts"] = saved
    blog = dict(previous.get("blog") or {})
    blog.update({"name": feed.get("name") or BLOG_NAME, "url": BLOG_URL, "rss": BLOG_RSS})
    if json.dumps(saved, ensure_ascii=False, sort_keys=True) != before or not previous.get("blog"):
        blog["updatedAt"] = now.isoformat(timespec="seconds")
    data["blog"] = blog

    if data != previous:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as output:
            temp = Path(output.name)
            try:
                json.dump(data, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.close()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
    return new_posts


def timestamp(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- CLI
def http(url: str, timeout: int = 30, tries: int = 3) -> bytes:
    last = None
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise RuntimeError(f"요청 실패: {url} ({last})")


def main() -> int:
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(here / "insights.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    now = dt.datetime.now(KST)
    feed = blog_feed(http(BLOG_RSS))
    posts = ipo_posts(feed["posts"])
    print(f"{feed['name']}: 전체 {len(feed['posts'])}개 · 공모주·청약 {len(posts)}개")
    for post in posts[:5]:
        print(f"  · {post['published'][:10]} {post['title']} ({post['category']})")
    if args.dry_run:
        return 0
    new_posts = update_posts(feed, now, args.path, summary_writer(os.environ.get("GEMINI_API_KEY")))
    print(f"insights.json 블로그 글: 새 글 {new_posts}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
