"""네이버 블로그 4곳의 공모주 글을 인사이트 탭(insights.json)에 붙입니다.

가져오는 곳
  - 재테크의 여왕 슈엔슈  https://rss.blog.naver.com/xuenxu.xml
  - 전광석화의 공모주 투자 https://rss.blog.naver.com/soonupp.xml
  - 안선생               https://rss.blog.naver.com/next200208.xml  (in.naver.com/lifehack)
  - 소유보다 경험(아이언)  https://rss.blog.naver.com/msql.xml

남기는 것
  블로그마다 공모주 글만 최근 7일 것을 남깁니다. 공모주 글 판단은 BLOGS 의 블로그별 설정을
  따릅니다(공모주 카테고리 / 막을 카테고리 / 제목에서 뺄 말). 공모주 카테고리 글이나 제목에
  `공모주`·`청약`이 있는 글은 본문에 키워드가 없어도 넣고, 시황 일기·주식운세·서평처럼
  한 줄 섞인 글은 카테고리로 뺍니다. `max_posts` 가 있는 블로그(아이언 4건)는 기간과 별개로
  발행일 최신순 상위 N건만 남겨, 하루 여러 건 올라와도 인사이트 탭을 덮지 않게 합니다.

저장 형태 (insights.json) — 예전 한 블로그 시절과 호환
  "blog":  {"name", "url", "rss", "updatedAt"}            ← 첫 블로그(슈엔슈) 사본, 예전 코드용
  "blogs": [{"id", "name", "url", "rss", "updatedAt"}, …]  ← 실제 4곳 목록
  "posts": {<글 번호>: {"title", "url", "category", "published", "collectedAt",
                        "source": 블로거 표시명, "blogId", "summary": [문장 3개], "summarySource"}}

  글 번호는 네이버 블로그 logNo 로, 블로그가 달라도 겹치지 않는 번호입니다.

  요약은 GEMINI_API_KEY 가 있으면 글 본문으로 3문장을 만들고("post"), 없으면 본문에서
  정보가 담긴 문장을 골라 씁니다("description"). 이미 AI 요약이 있는 글은 다시 만들지 않고,
  본문 발췌로만 된 글은 실행마다 조금씩 AI 요약으로 올립니다.

사용법
  python3 scripts/update_blog_posts.py [--path insights.json] [--dry-run] [--blog xuenxu]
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

# 블로그별 수집 설정
#   id·name·url·rss   : 저장·표시에 쓰는 값 (name 은 화면에 보이는 블로거 이름)
#   ipo_categories    : 이 말이 들어간 카테고리 글은 공모주 글로 봅니다
#   blocked_categories: 이 말이 들어간 카테고리 글은 뺍니다(시황 일기·주식운세·서평 등)
#   blocked_title     : 제목에 이 말이 있으면 뺍니다(다른 상품 안내 글)
#   max_posts         : 블로그별 최대 보관·노출 글 수(없으면 기간 기준만). 발행일 최신순 상위 N건만 남깁니다
BLOGS = (
    {
        "id": "xuenxu",
        "name": "재테크의 여왕 슈엔슈",
        "url": "https://blog.naver.com/xuenxu",
        "rss": "https://rss.blog.naver.com/xuenxu.xml",
        "ipo_categories": ("공모주",),
        "blocked_categories": ("따끈한 경제소식", "재테크 뉴스"),
        "blocked_title": ("ELS", "국채"),
    },
    {
        "id": "soonupp",
        "name": "전광석화의 공모주 투자",
        "url": "https://blog.naver.com/soonupp",
        "rss": "https://rss.blog.naver.com/soonupp.xml",
        "ipo_categories": ("IPO공모주", "실권주", "보유주식 매도"),
        "blocked_categories": ("호로스 주식운세", "책(서평)"),
        "blocked_title": (),
    },
    {
        "id": "next200208",
        "name": "안선생",
        "url": "https://blog.naver.com/next200208",
        "rss": "https://rss.blog.naver.com/next200208.xml",
        "ipo_categories": ("공모주",),
        "blocked_categories": ("피드메이커",),
        "blocked_title": (),
    },
    {
        "id": "msql",
        "name": "소유보다 경험 (아이언)",
        "url": "https://blog.naver.com/msql",
        "rss": "https://rss.blog.naver.com/msql.xml",
        "ipo_categories": ("기업분석", "수요예측", "배정", "청약당일", "일정", "실권주"),
        "blocked_categories": (),
        "blocked_title": (),
        "max_posts": 4,   # 하루에도 여러 건 올라와 인사이트 탭을 덮어서 최신 4건만 둡니다
    },
)

# 예전 코드·테스트가 쓰는 이름 (첫 블로그)
BLOG_NAME = BLOGS[0]["name"]
BLOG_URL = BLOGS[0]["url"]
BLOG_RSS = BLOGS[0]["rss"]

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

KST = dt.timezone(dt.timedelta(hours=9))
KEYWORDS = ("공모주", "청약")
# 요약에 넣지 않는, 정보가 아닌 문장
NOISE_SENTENCE = ("안녕하세요", "벌써", "아래 링크", "관련 기사", "클릭", "ㅋㅋ", "ㅎㅎ", "감사합니다")

POST_ID = re.compile(r"(\d{6,})")
WEEK = dt.timedelta(days=7)
DAY = dt.timedelta(days=1)
KEEP_DAYS = 14            # 저장은 7일 표시분보다 넉넉히 두고 이 기간이 지나면 지웁니다
MAX_SUMMARY_CHARS = 160   # 요약 한 문장 길이 상한
MAX_GEMINI_PER_RUN = 6    # 한 실행에서 AI로 요약하는 새 글 수


def blog_config(blog=None) -> dict:
    """블로그 설정 — id 문자열·dict·None 을 모두 받습니다."""
    if isinstance(blog, dict):
        return blog
    if isinstance(blog, str):
        for item in BLOGS:
            if item["id"] == blog:
                return item
        raise ValueError(f"모르는 블로그입니다: {blog}")
    return BLOGS[0]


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


def post_number(link: str) -> str:
    """글 번호(logNo) — PostView 주소의 logNo, 없으면 주소 마지막 경로의 숫자.

    블로그 id 에 숫자가 들어 있는 곳(next200208)이 있어서, 주소 전체에서 처음 보이는
    숫자를 잡으면 글 번호 대신 블로그 id 를 집게 됩니다. 그래서 마지막 경로만 봅니다.
    """
    query = re.search(r"[?&]logNo=(\d{6,})", link)
    if query:
        return query.group(1)
    path = re.sub(r"[?#].*$", "", link).rstrip("/")
    tail = path.rsplit("/", 1)[-1]
    match = POST_ID.fullmatch(tail)
    return match.group(1) if match else ""


def blog_feed(raw: bytes | str, blog=None) -> dict:
    """블로그 RSS 를 글 목록으로. 글 주소는 추적 파라미터를 뗀 원문 주소로 둡니다."""
    config = blog_config(blog)
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    root = ET.fromstring(text.lstrip("\ufeff").strip())
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS 에 channel 이 없습니다.")
    posts = []
    for item in channel.findall("item"):
        raw_link = (item.findtext("link") or "").strip()
        link = re.sub(r"[?#].*$", "", raw_link)
        title = strip_html(item.findtext("title") or "")
        number = post_number(raw_link)
        published = iso_published(item.findtext("pubDate") or "")
        if not number or not title or not published:
            continue
        posts.append({
            "id": number,
            "title": title,
            "url": link,
            "category": strip_html(item.findtext("category") or ""),
            "published": published,
            "text": strip_html(item.findtext("description") or ""),
            "source": config["name"],
            "blogId": config["id"],
        })
    name = config.get("name") or strip_html(channel.findtext("title") or "") or BLOG_NAME
    return {"id": config["id"], "name": name, "url": config["url"], "rss": config["rss"],
            "posts": posts}


def is_ipo_post(post: dict, blog=None) -> bool:
    """공모주·청약 글인지 블로그별 설정으로 판단합니다.

    - 제목에 블로그별 금지어(ELS·국채 등) → 다른 상품 안내 글이라 뺍니다.
    - 블로그별 금지 카테고리(시황 일기·주식운세·서평 등) → 뺍니다.
    - 블로그별 공모주 카테고리 → 본문 키워드가 없어도 넣습니다.
    - 제목에 키워드 → 넣습니다.
    - 그 밖에는 본문에 키워드가 있을 때만 넣습니다(재테크 일정 글 등).
    """
    config = blog_config(blog)
    title, category, body = post.get("title", ""), post.get("category", ""), post.get("text", "")
    if any(word in title for word in config.get("blocked_title") or ()):
        return False
    if any(word in category for word in config.get("blocked_categories") or ()):
        return False
    if any(word in category for word in config.get("ipo_categories") or KEYWORDS):
        return True
    if any(word in title for word in KEYWORDS):
        return True
    return any(word in body for word in KEYWORDS)


def ipo_posts(posts: list[dict], blog=None) -> list[dict]:
    return [post for post in posts if is_ipo_post(post, blog)]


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
         "blog": post.get("source", ""),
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
def update_posts(feeds, now: dt.datetime, path, summarize=None) -> int:
    """insights.json 의 posts·blogs 를 갱신하고 새로 들어온 글 수를 돌려줍니다.

    feeds 는 blog_feed 가 돌려준 dict 하나 또는 그 목록입니다(예전 호출 호환).
    """
    feeds = [feeds] if isinstance(feeds, dict) else list(feeds or [])
    path = Path(path)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = dict(previous)
    saved = {post_id: dict(post) for post_id, post in (previous.get("posts") or {}).items()}
    before = json.dumps(saved, ensure_ascii=False, sort_keys=True)

    # 예전 저장분(블로그 한 곳 시절)은 글 주소로 출처를 채워 넣습니다.
    for config in BLOGS:
        for post in saved.values():
            if post.get("source") and post.get("blogId"):
                continue
            match = re.match(r"https://blog\.naver\.com/([^/]+)/", str(post.get("url") or ""))
            if match and match.group(1) == config["id"]:
                post.setdefault("source", config["name"])
                post.setdefault("blogId", config["id"])

    touched: set[str] = set()
    for feed in feeds:
        blog = blog_config(feed.get("id") or feed.get("blogId"))
        for post in ipo_posts(feed.get("posts") or [], blog):
            published = timestamp(post.get("published"))
            if not published or not now - WEEK <= published <= now + DAY:
                continue
            entry = saved.get(post["id"]) or {}
            snapshot = json.dumps(entry, ensure_ascii=False, sort_keys=True)
            # 새 글, 그리고 본문 발췌로만 된 글은 AI 요약으로 올립니다(실행마다 예산만큼).
            if summarize and (not entry.get("summary") or entry.get("summarySource") == "description"):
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
                "source": post.get("source") or blog["name"],
                "blogId": post.get("blogId") or blog["id"],
                "collectedAt": entry.get("collectedAt") or now.isoformat(timespec="seconds"),
            })
            saved[post["id"]] = entry
            if json.dumps(entry, ensure_ascii=False, sort_keys=True) != snapshot:
                touched.add(blog["id"])

    # 표시는 7일이지만 저장은 KEEP_DAYS 까지 — 수집이 며칠 비어도 글이 사라지지 않게
    cutoff = now - dt.timedelta(days=KEEP_DAYS)
    for post_id in [key for key, post in saved.items()
                    if not (timestamp(post.get("published")) and timestamp(post["published"]) >= cutoff)]:
        del saved[post_id]
        touched.add(str((previous.get("posts") or {}).get(post_id, {}).get("blogId") or ""))

    # 블로그별 보관 상한 — 기간과 별개로 블로그마다 발행일 최신 N건만 남깁니다(아이언 4건).
    # 지운 글이 종합 요약(today·weekly)의 인용 목록에 있으면 인용 묶음이 바뀌므로 다음 수집에서
    # update_insights 의 refresh_rollups 가 남은 글로 요약을 다시 만듭니다.
    for blog in BLOGS:
        limit = blog.get("max_posts")
        if not limit:
            continue
        owned = [post_id for post_id, post in saved.items() if post.get("blogId") == blog["id"]]
        if len(owned) <= limit:
            continue
        owned.sort(key=lambda post_id: published_order(saved[post_id]), reverse=True)
        for post_id in owned[limit:]:
            del saved[post_id]
            touched.add(blog["id"])

    new_posts = len(set(saved) - set(previous.get("posts") or {}))
    data["posts"] = saved

    # 블로그 목록 — 이번에 못 읽은 블로그도 예전 값을 그대로 둡니다.
    metas: list[dict] = [dict(item) for item in (previous.get("blogs") or []) if isinstance(item, dict)]
    index = {item.get("id"): item for item in metas}
    for feed in feeds:
        blog = blog_config(feed.get("id") or feed.get("blogId"))
        meta = index.get(blog["id"])
        if meta is None:
            meta = {"id": blog["id"]}
            metas.append(meta)
        meta.update({"name": blog["name"], "url": blog["url"], "rss": blog["rss"]})
        if blog["id"] in touched or not meta.get("updatedAt"):
            meta["updatedAt"] = now.isoformat(timespec="seconds")
        index[blog["id"]] = meta
    # 설정에 있는 블로그는 한 번도 못 읽었어도 목록에 둡니다.
    for blog in BLOGS:
        if blog["id"] not in index:
            metas.append({"id": blog["id"], "name": blog["name"], "url": blog["url"],
                          "rss": blog["rss"], "updatedAt": now.isoformat(timespec="seconds")})
            index[blog["id"]] = metas[-1]
    order = {blog["id"]: position for position, blog in enumerate(BLOGS)}
    metas.sort(key=lambda item: order.get(item.get("id"), len(order)))
    data["blogs"] = metas

    # 예전 코드가 읽는 "blog" — 첫 블로그(슈엔슈) 사본
    first = dict(index.get(BLOGS[0]["id"]) or {})
    blog_block = dict(previous.get("blog") or {})
    blog_block.update({"name": first.get("name") or BLOG_NAME,
                       "url": first.get("url") or BLOG_URL,
                       "rss": first.get("rss") or BLOG_RSS})
    if BLOGS[0]["id"] in touched or not blog_block.get("updatedAt"):
        blog_block["updatedAt"] = first.get("updatedAt") or now.isoformat(timespec="seconds")
    data["blog"] = blog_block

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


def published_order(post: dict):
    """최신순 정렬 키 — 발행 시각을 아는 글을 먼저, 같은 조건이면 시각이 늦은 글을 먼저 둡니다."""
    moment = timestamp(post.get("published"))
    return (moment is not None, moment or 0)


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


def collect(now: dt.datetime, path, dry_run: bool = False, blogs=None) -> int:
    """설정된 블로그 RSS 를 모두 읽어 insights.json 에 반영하고 새 글 수를 돌려줍니다.

    한 블로그가 실패해도 나머지는 계속합니다(실패한 블로그는 예전 저장분을 그대로 둡니다).
    """
    feeds = []
    for blog in blogs or BLOGS:
        try:
            feed = blog_feed(http(blog["rss"]), blog)
        except Exception as exc:  # noqa: BLE001 - 한 블로그 실패가 나머지를 막지 않게
            print(f"{blog['name']}: RSS 실패 {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        posts = ipo_posts(feed["posts"], blog)
        feeds.append(feed)
        print(f"{feed['name']} ({blog['id']}): 전체 {len(feed['posts'])}개 · 공모주·청약 {len(posts)}개")
        for post in posts[:5]:
            print(f"  · {post['published'][:10]} {post['title']} ({post['category']})")
    if dry_run:
        return 0
    if not feeds:
        print("수집된 블로그가 없습니다. insights.json 을 쓰지 않습니다.", file=sys.stderr)
        return 0
    return update_posts(feeds, now, path, summary_writer(os.environ.get("GEMINI_API_KEY")))


def main() -> int:
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(here / "insights.json"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--blog", action="append", help="이 블로그 id 만 수집합니다(여러 번 쓸 수 있음).")
    args = ap.parse_args()

    now = dt.datetime.now(KST)
    wanted = set(args.blog or [])
    blogs = [blog for blog in BLOGS if not wanted or blog["id"] in wanted]
    if args.dry_run:
        collect(now, args.path, dry_run=True, blogs=blogs)
        return 0
    new_posts = collect(now, args.path, blogs=blogs)
    print(f"insights.json 블로그 글: 새 글 {new_posts}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
