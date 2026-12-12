#!/usr/bin/env python3
"""Publish one approved text to @ipo.mydon using the existing Threads credentials."""
import os
import re
from urllib.parse import quote, urlsplit

from post_threads import (
    API_BASE, MAX_LEN, ThreadsError, _http_json, create_container,
    publish_container, threads_len, worker_get_token,
)

HANDLE = "ipo.mydon"


def say(text):
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(text + "\n\n")


def graph_get(path, token, **params):
    return _http_json("GET", f"{API_BASE}/{path}", params, bearer=token)


def credentials():
    worker = os.environ.get("PUSH_WORKER_URL", "")
    key = os.environ.get("PUSH_API_KEY", "")
    if worker and key:
        saved = worker_get_token(worker, key)
        if saved.get("configured") and saved.get("user_id") and saved.get("access_token"):
            return str(saved["user_id"]), str(saved["access_token"])
    return os.environ.get("THREADS_USER_ID", ""), os.environ.get("THREADS_ACCESS_TOKEN", "")


def safe_url(raw):
    url = urlsplit(str(raw or ""))
    if (url.scheme == "https" and url.netloc in {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}
            and re.fullmatch(r"/@ipo\.mydon/post/[\w-]+/?", url.path, re.ASCII)):
        return f"https://www.threads.com{url.path}"
    return ""


def main():
    text = os.environ.get("THREADS_POST_TEXT", "").replace("\r\n", "\n").replace(r"\n", "\n")
    length = threads_len(text)
    if not text.strip() or length > MAX_LEN or "\x00" in text:
        say(f"본문은 비어 있지 않아야 하며 {MAX_LEN}자 이하여야 합니다. 현재 {length}자.")
        return 2

    if os.environ.get("THREADS_PUBLISH") != "true":
        say(f"미리보기: {length}/{MAX_LEN}자 · API 호출 및 발행 없음.")
        # Indented Markdown code block. Only the summary receives the literal input.
        if path := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(path, "a", encoding="utf-8") as summary:
                summary.write("".join(f"    {line}\n" for line in text.split("\n")) + "\n")
        return 0

    if (os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        say("실제 발행은 main의 최초 실행에서만 가능합니다. 실패한 발행은 재실행하지 마세요.")
        return 2

    try:
        user_id, token = credentials()
        if not user_id or not token:
            say("기존 Threads 인증 설정을 찾지 못했습니다. 발행하지 않았습니다.")
            return 2
        account = graph_get("me", token, fields="id,username")
        if str(account.get("id")) != user_id or account.get("username") != HANDLE:
            say("연동 계정이 @ipo.mydon과 일치하지 않습니다. 발행하지 않았습니다.")
            return 2
        recent = graph_get("me/threads", token, fields="id,text,permalink", limit=25)
        rows = recent.get("data")
        if not isinstance(rows, list):
            raise ThreadsError("최근 글을 확인하지 못함")
        for post in rows:
            if post.get("text") == text:
                url = safe_url(post.get("permalink"))
                say("같은 글이 이미 있습니다. 다시 발행하지 않았습니다." + (f" {url}" if url else ""))
                return 0
        container = create_container(API_BASE, user_id, text, token)
    except (ThreadsError, OSError, ValueError):
        say("발행 전 확인에 실패했습니다. 외부 응답과 인증 정보는 출력하지 않습니다.")
        return 1

    try:
        media = publish_container(API_BASE, user_id, container, token, attempts=1)
    except (ThreadsError, OSError, ValueError):
        say("발행 결과가 확인되지 않습니다. 프로필을 먼저 확인하고 재실행하지 마세요.")
        return 1

    if re.fullmatch(r"[0-9]+", media):
        try:
            url = safe_url(graph_get(quote(media, safe=""), token, fields="permalink").get("permalink"))
        except (ThreadsError, OSError, ValueError):
            url = ""
        say(f"발행 완료: {url or ('게시물 ID ' + media + ' · 링크는 프로필에서 확인해 주세요.')}")
    else:
        say("발행 완료 응답을 받았습니다. 게시물 링크는 프로필에서 확인해 주세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
