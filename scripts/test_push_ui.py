#!/usr/bin/env python3
"""웹 푸시 UI 검증 — 미구독 띠 · 구독 중 띠 · 설정 시트 · .ics 캘린더 · 체크 동기화

usage:
  python3 scripts/test_push_ui.py

data.json 을 로컬 HTTP 로 띄우고(390×844 · 다크 · 320px) 실제 index.html·app.js 그대로 엽니다.
실제 푸시 서비스에는 붙지 않습니다 — Service Worker 구독은 스크립트로 흉내 내고,
Worker(/subscribe) 호출은 가로채 응답만 확인합니다.

확인 항목
- 미구독: 남색 띠 · '알림 켜기' · 세로 잘림/가로 스크롤 없음 · 320px 에서도 한 줄 유지
- 구독 중: '알림 켜짐 · 내 청약 N종목 감시 중' + '다음: …' + [설정]
- 설정 시트: 제목 '공모주 웹 푸시 설정' · '로그인 없음' · 토글 3개(기본 ON·ON·OFF) ·
  버튼 '알림 끄기'/'저장하기' · ESC 로 닫힘 · 저장 시 /subscribe 로 prefs 전송
- .ics: 내려받은 파일이 RFC 5545 형식(CRLF·75옥텟 접기·VTIMEZONE·VALARM)이고
  체크한 종목만, 상장일 08:40 / 마감일 14:00 일정으로 들어 있는지
- 체크 변경 → 감시 목록(watched)이 /subscribe 로 동기화되는지
- 다크 모드 띠·시트 배경이 다크 토큰인지, 텍스트 대비가 유지되는지
"""

from __future__ import annotations

import asyncio
import functools
import http.server
import json
import re
import socketserver
import sys
import threading
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
PORT = 8793
BASE = f"http://127.0.0.1:{PORT}"
DAY = "2026-12-11"

UA_ANDROID = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36")
UA_KAKAO = UA_ANDROID + " KAKAOTALK/10.5.5"
UA_IOS_KAKAO = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
                "(KHTML, like Gecko) Mobile/15E148 KAKAOTALK/10.5.5")

RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> bool:
    RESULTS.append((bool(ok), name, str(detail)))
    return bool(ok)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):  # 조용히
        pass


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


SW_STUB = """
(() => {
  const sub = {
    endpoint: 'https://fcm.googleapis.com/fcm/send/test-endpoint',
    toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/test-endpoint',
                     keys: { p256dh: 'BTestKeyBTestKeyBTestKey', auth: 'authTest' } }),
    unsubscribe: () => Promise.resolve(true)
  };
  const reg = {
    pushManager: {
      getSubscription: () => Promise.resolve(%s),
      subscribe: () => Promise.resolve(sub)
    },
    showNotification: () => Promise.resolve(),
    addEventListener: () => {}
  };
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: { ready: Promise.resolve(reg), register: () => Promise.resolve(reg), controller: null, addEventListener: () => {} }
  });
  /* 헤드리스 크로미움은 알림 권한이 denied 로 시작합니다 — 허용된 브라우저와 같은 상태로 */
  class FakeNotification {
    static permission = 'granted';
    static requestPermission() { return Promise.resolve('granted'); }
  }
  Object.defineProperty(window, 'Notification', { configurable: true, value: FakeNotification });
  window.__pushTestSub = sub;
})();
"""


async def new_page(browser, *, ua=UA_ANDROID, sub=False, prefs=None, theme=None, width=390, on_state=False):
    ctx = await browser.new_context(
        viewport={"width": width, "height": 844},
        device_scale_factor=2,
        is_mobile=True,
        has_touch=True,
        user_agent=ua,
        locale="ko-KR",
        timezone_id="Asia/Seoul",
        accept_downloads=True,
        permissions=["notifications"],
    )
    page = await ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    posts: list[dict] = []

    async def handle_push(route):
        body = route.request.post_data
        try:
            posts.append(json.loads(body or "{}"))
        except ValueError:
            posts.append({"raw": body})
        await route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "isNew": False}))
    await page.route("https://push.mydon.kr/**", handle_push)

    await page.add_init_script(SW_STUB % ("sub" if sub else "null"))
    await page.goto(f"{BASE}/?date={DAY}", wait_until="networkidle")
    if prefs or theme or on_state:
        await page.evaluate(
            """([prefs, theme, on]) => {
                if (prefs) localStorage.setItem('mydon-push-prefs', JSON.stringify(prefs));
                if (theme) localStorage.setItem('mydon-theme', theme);
                if (on) localStorage.setItem('mydon-push-on', '1');
            }""",
            [prefs, theme, on_state],
        )
        await page.reload(wait_until="networkidle")
    await page.wait_for_selector("#pushbar:not([hidden])", timeout=8000)
    return ctx, page, errors, posts


def parse_ics(text: str) -> list[str]:
    """줄 단위로 풀어 준다(접힌 줄은 이어 붙임)."""
    physical = text.split("\r\n")
    lines: list[str] = []
    for ln in physical:
        if ln.startswith(" ") and lines:
            lines[-1] += ln[1:]
        elif ln:
            lines.append(ln)
    return lines


def ics_value(lines: list[str], key: str) -> list[str]:
    out = []
    for ln in lines:
        if ln.startswith(key + ":") or ln.startswith(key + ";"):
            out.append(ln.split(":", 1)[1] if ":" in ln else "")
    return out


async def main() -> int:
    httpd = serve()
    ok_all = True
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()

            # ── 1. 미구독 띠 ────────────────────────────────
            ctx, page, errors, _ = await new_page(browser, sub=False)
            bar_text = (await page.inner_text("#pushbar")).replace("\n", " ")
            check("상장일·청약 마감 놓치지 마세요" in bar_text, "off: 제목", bar_text)
            check("알림 켜기" in bar_text, "off: [알림 켜기]")
            style = await page.eval_on_selector(".push-bar", """el => {
                const s = getComputedStyle(el);
                const r = el.getBoundingClientRect();
                const b = el.querySelector('.push-btn').getBoundingClientRect();
                const t = el.querySelector('.push-bar-txt b').getBoundingClientRect();
                return { bg: s.backgroundImage, color: s.color, h: r.height, btn_h: b.height,
                         btn_right: b.right, box_right: r.right, txt_h: t.height,
                         scroll: document.documentElement.scrollWidth - window.innerWidth };
            }""")
            check("gradient" in style["bg"], "off: 남색 그라데이션 배경", style["bg"][:60])
            check(style["btn_h"] >= 32, "off: 버튼 높이 32px 이상", style["btn_h"])
            check(style["btn_right"] <= style["box_right"] + 1, "off: 버튼이 띠 밖으로 안 나감")
            check(style["scroll"] <= 0, "off: 가로 스크롤 없음", style["scroll"])
            check(not errors, "off: 콘솔 에러 없음", errors)

            # 320px 좁은 화면 — 한 줄 유지, 가로 스크롤 없음
            ctx2 = await browser.new_context(viewport={"width": 320, "height": 700}, is_mobile=True,
                                             has_touch=True, user_agent=UA_ANDROID, locale="ko-KR")
            p2 = await ctx2.new_page()
            await p2.add_init_script(SW_STUB % "null")
            await p2.goto(f"{BASE}/?date={DAY}", wait_until="networkidle")
            await p2.wait_for_selector("#pushbar:not([hidden])")
            narrow = await p2.evaluate("""() => {
                const el = document.querySelector('.push-bar');
                const r = el.getBoundingClientRect();
                const b = el.querySelector('.push-btn').getBoundingClientRect();
                return { scroll: document.documentElement.scrollWidth - window.innerWidth,
                         same_row: Math.abs(b.top - r.top) < r.height, btn_right: b.right, box_right: r.right };
            }""")
            check(narrow["scroll"] <= 0, "320px: 가로 스크롤 없음", narrow["scroll"])
            check(narrow["same_row"] and narrow["btn_right"] <= narrow["box_right"] + 1,
                  "320px: 버튼이 띠 안 한 줄", narrow)
            await ctx2.close()

            # 320px 좁은 화면 — 인앱 안내 문구가 길어져도 넘치지 않는지
            ctx3 = await browser.new_context(viewport={"width": 320, "height": 700}, is_mobile=True,
                                             has_touch=True, user_agent=UA_KAKAO, locale="ko-KR")
            p3 = await ctx3.new_page()
            await p3.goto(f"{BASE}/?date={DAY}", wait_until="networkidle")
            await p3.wait_for_selector("#pushbar:not([hidden])")
            narrow_alt = await p3.evaluate("""() => {
                const el = document.querySelector('.push-bar');
                const r = el.getBoundingClientRect();
                const b = el.querySelector('.push-btn').getBoundingClientRect();
                return { scroll: document.documentElement.scrollWidth - window.innerWidth,
                         btn_right: b.right, box_right: r.right };
            }""")
            check(narrow_alt["scroll"] <= 0, "320px 인앱: 가로 스크롤 없음", narrow_alt)
            check(narrow_alt["btn_right"] <= narrow_alt["box_right"] + 1,
                  "320px 인앱: 버튼이 띠 안", narrow_alt)
            await ctx3.close()

            # ── 2. 구독 중 띠 + 설정 시트 ───────────────────
            ctx, page, errors, posts = await new_page(browser, sub=True, on_state=True)

            # 체크한 종목이 있을 때의 카운트·다음 알림
            await page.locator('.my-toggle[data-my="s:deseutinpawo"]:visible').first.click()   # 12/14 마감
            await page.click("#tab-schedule")
            await page.wait_for_selector('.my-toggle[data-my="s:dabio"]')
            await page.locator('.my-toggle[data-my="s:dabio"]:visible').first.click()          # 12/18 상장
            await page.click("#tab-today")
            on_text = (await page.inner_text("#pushbar")).replace("\n", " ")
            check("알림 켜짐" in on_text and "내 청약 2종목 감시 중" in on_text, "on: 구독 중 띠 문구", on_text)
            check(re.search(r"다음: 12/14\(월\) 14:00 데스틴파워 마감", on_text), "on: 다음 알림 문구", on_text)
            check((await page.locator(".push-bar.is-on").count()) == 1, "on: 옅은 파랑 띠 클래스")
            on_bg = await page.eval_on_selector(".push-bar.is-on", "el => getComputedStyle(el).backgroundColor")
            check(on_bg != "rgba(0, 0, 0, 0)", "on: 배경색 지정", on_bg)

            # 체크 변경 → watched 동기화 (0.7초 묶음)
            await page.wait_for_timeout(1200)
            watched_posts = [b for b in posts if isinstance(b.get("watched"), list)]
            check(bool(watched_posts) and "dabio" in watched_posts[-1]["watched"],
                  "on: 체크 변경이 watched 로 동기화", watched_posts[-1] if watched_posts else None)

            # 설정 시트
            await page.click("#push-settings")
            await page.wait_for_selector("#push-sheet:not([hidden])")
            await page.wait_for_timeout(320)   # 시트 올라오는 애니메이션(0.2s) 뒤에 측정
            sheet = (await page.inner_text("#push-sheet")).replace("\n", " ")
            check("공모주 웹 푸시 설정" in sheet, "시트: 제목", sheet[:60])
            check("로그인 없음" in sheet, "시트: '로그인 없음' 태그")
            toggles = await page.evaluate("""() => ({
                a: document.getElementById('pref-my-listing').checked,
                b: document.getElementById('pref-my-closing').checked,
                c: document.getElementById('pref-all-listing').checked,
                labels: [...document.querySelectorAll('.ps-txt b')].map(e => e.textContent.trim())
            })""")
            check(toggles["a"] and toggles["b"] and not toggles["c"], "시트: 기본 ON·ON·OFF", toggles)
            check(toggles["labels"] == ["내 청약 종목 · 상장일 아침 알림",
                                        "내 청약 종목 · 마감일 리마인드",
                                        "전체 종목 · 오늘 상장일 아침 알림"], "시트: 토글 3개 문구", toggles["labels"])
            buttons = await page.evaluate("""() => [...document.querySelectorAll('.ps-actions .ps-btn')]
                .map(e => ({ text: e.textContent.trim(), h: e.getBoundingClientRect().height }))""")
            check([b["text"] for b in buttons] == ["알림 끄기", "저장하기"], "시트: 버튼 2개", buttons)
            check(min(b["h"] for b in buttons) >= 44, "시트: 버튼 44px 이상", buttons)
            sheet_geom = await page.evaluate("""() => {
                const s = document.querySelector('.ps').getBoundingClientRect();
                return { top: s.top, bottom: s.bottom, vh: window.innerHeight,
                         scroll: document.documentElement.scrollWidth - window.innerWidth };
            }""")
            check(sheet_geom["bottom"] <= sheet_geom["vh"] + 1 and sheet_geom["top"] >= 0,
                  "시트: 화면 안에 들어옴", sheet_geom)
            check(sheet_geom["scroll"] <= 0, "시트: 가로 스크롤 없음")

            # ESC 닫힘
            await page.keyboard.press("Escape")
            check(await page.locator("#push-sheet").is_hidden(), "시트: ESC 로 닫힘")

            # 토글 변경 후 저장 → prefs 전송
            await page.click("#push-settings")
            await page.click('label[for="pref-all-listing"]')
            await page.click('label[for="pref-my-closing"]')
            await page.wait_for_timeout(200)
            toggled = await page.evaluate("""() => ({
                a: document.getElementById('pref-my-listing').checked,
                b: document.getElementById('pref-my-closing').checked,
                c: document.getElementById('pref-all-listing').checked
            })""")
            check(toggled == {"a": True, "b": False, "c": True}, "시트: 행을 눌러도 토글이 바뀜", toggled)
            posts.clear()
            await page.click("#push-save")
            await page.wait_for_timeout(500)
            check(await page.locator("#push-sheet").is_hidden(), "저장: 시트 닫힘")
            saved = [b for b in posts if isinstance(b.get("prefs"), dict)]
            check(bool(saved) and saved[-1]["prefs"] == {"myListing": True, "myClosing": False, "allListing": True},
                  "저장: 토글 값이 prefs 로 전송", saved[-1]["prefs"] if saved else None)
            stored = await page.evaluate("localStorage.getItem('mydon-push-prefs')")
            check(json.loads(stored) == {"myListing": True, "myClosing": False, "allListing": True},
                  "저장: localStorage 에도 남음", stored)

            # 알림 끄기 → 미구독 띠로
            await page.click("#push-settings")
            await page.click("#push-off")
            await page.wait_for_timeout(500)
            check("알림 켜기" in (await page.inner_text("#pushbar")), "끄기: 미구독 띠로 복귀")
            check((await page.evaluate("localStorage.getItem('mydon-push-on')")) is None, "끄기: 플래그 삭제")
            check(not errors, "on: 콘솔 에러 없음", errors)
            await ctx.close()

            # ── 3. iOS·인앱 대체 띠 + .ics ──────────────────
            ctx, page, errors, _ = await new_page(browser, ua=UA_KAKAO, sub=False)
            alt = (await page.inner_text("#pushbar")).replace("\n", " ")
            check("iOS·인앱에서는 캘린더 파일로 알림 받기" in alt, "alt: 대체 띠 문구", alt)
            check("캘린더(.ics)" in alt, "alt: .ics 버튼")
            check("카톡에선 캘린더(.ics) · 크롬 등 브라우저에서 열면 웹 푸시 가능" in alt,
                  "alt: 인앱(안드로이드) 부제 — 크롬에서 열면 푸시", alt)
            check("사파리 홈 화면 추가 시 웹 푸시" not in alt, "alt: 안드로이드에 iOS 안내 없음", alt)
            alt_geom = await page.evaluate("""() => {
                const el = document.querySelector('.push-bar');
                const r = el.getBoundingClientRect();
                const b = el.querySelector('.push-btn').getBoundingClientRect();
                return { scroll: document.documentElement.scrollWidth - window.innerWidth,
                         btn_right: b.right, box_right: r.right };
            }""")
            check(alt_geom["scroll"] <= 0, "alt: 가로 스크롤 없음", alt_geom)
            check(alt_geom["btn_right"] <= alt_geom["box_right"] + 1, "alt: 버튼이 띠 밖으로 안 나감", alt_geom)
            await page.click("#push-ics")
            async with page.expect_download(timeout=8000) as dl:
                await page.click("#push-ics")
            download = await dl.value
            path = await download.path()
            raw = Path(path).read_bytes()
            text = raw.decode("utf-8")
            check(download.suggested_filename.endswith(".ics"), "ics: 파일명", download.suggested_filename)
            check(text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n"),
                  "ics: VCALENDAR 시작/끝 + CRLF")
            check("\n\n" not in text.replace("\r\n", "\n"), "ics: 빈 줄 없음")
            lines = parse_ics(text)
            check("VERSION:2.0" in lines and "PRODID:-//mydon//ipo push calendar//KO" in lines, "ics: 필수 속성")
            check("TZID:Asia/Seoul" in lines and "TZOFFSETTO:+0900" in lines, "ics: Asia/Seoul VTIMEZONE")
            starts = ics_value(lines, "DTSTART")
            check(any(s.endswith("T084000") for s in starts), "ics: 상장일 08:40 일정", starts[:4])
            check(any(s.endswith("T140000") for s in starts), "ics: 마감일 14:00 일정", starts[:4])
            check(lines.count("BEGIN:VALARM") == lines.count("END:VALARM") == lines.count("BEGIN:VEVENT"),
                  "ics: 일정마다 알림(VALARM) 1개", lines.count("BEGIN:VEVENT"))
            check("TRIGGER:-PT0M" in lines, "ics: 시작 시각 알림")
            uids = ics_value(lines, "UID")
            check(len(uids) == len(set(uids)), "ics: UID 중복 없음", len(uids))
            summaries = ics_value(lines, "SUMMARY")
            check(all(s.startswith("[마이돈] ") for s in summaries), "ics: 일정 제목 접두어", summaries[:3])
            bad_fold = [ln for ln in text.split("\r\n") if len(ln.encode("utf-8")) > 75]
            check(not bad_fold, "ics: 75옥텟 넘는 줄 없음", bad_fold[:2])

            # 체크한 종목만 — 다비오만 체크하고 다시 받으면 그 종목 일정만
            await page.click("#tab-schedule")
            await page.wait_for_selector('.my-toggle[data-my="s:dabio"]')
            await page.locator('.my-toggle[data-my="s:dabio"]:visible').first.click()
            await page.click("#tab-today")
            await page.wait_for_timeout(200)
            async with page.expect_download(timeout=8000) as dl:
                await page.click("#push-ics")
            download = await dl.value
            text2 = Path(await download.path()).read_bytes().decode("utf-8")
            summaries2 = ics_value(parse_ics(text2), "SUMMARY")
            check(len(summaries2) >= 1 and all("다비오" in s for s in summaries2),
                  "ics: 체크한 종목만 담김", summaries2)
            check("다비오 상장일" in " ".join(summaries2), "ics: 상장일 일정 포함", summaries2)
            check(not errors, "alt: 콘솔 에러 없음", errors)
            await ctx.close()

            # ── 3b. iOS 인앱(카톡) — 사파리 홈 화면 추가 안내 ─────────
            ctx, page, errors, _ = await new_page(browser, ua=UA_IOS_KAKAO, sub=False)
            alt_ios = (await page.inner_text("#pushbar")).replace("\n", " ")
            check("카톡에선 캘린더(.ics) · 사파리 홈 화면 추가 시 웹 푸시" in alt_ios,
                  "alt: iOS 인앱 부제 — 사파리 홈 화면 추가", alt_ios)
            check("크롬 등 브라우저에서 열면 웹 푸시 가능" not in alt_ios, "alt: iOS 에 안드로이드 안내 없음", alt_ios)
            ios_geom = await page.evaluate("""() => {
                const el = document.querySelector('.push-bar');
                const r = el.getBoundingClientRect();
                const b = el.querySelector('.push-btn').getBoundingClientRect();
                return { scroll: document.documentElement.scrollWidth - window.innerWidth,
                         btn_right: b.right, box_right: r.right };
            }""")
            check(ios_geom["scroll"] <= 0 and ios_geom["btn_right"] <= ios_geom["box_right"] + 1,
                  "alt: iOS 인앱 띠 레이아웃", ios_geom)
            check(not errors, "alt: iOS 인앱 콘솔 에러 없음", errors)
            await ctx.close()

            # ── 4. 다크 모드 ────────────────────────────────
            ctx, page, errors, _ = await new_page(browser, sub=True, on_state=True, theme="dark")
            dark = await page.evaluate("""() => {
                const on = document.querySelector('.push-bar.is-on');
                return { bg: getComputedStyle(on).backgroundColor,
                         color: getComputedStyle(on.querySelector('b')).color,
                         body: getComputedStyle(document.body).backgroundColor };
            }""")
            check(dark["body"] == "rgb(16, 16, 18)", "다크: 페이지 배경 토큰", dark["body"])
            check(dark["bg"] == "rgb(22, 36, 58)", "다크: 구독 띠 배경(--blue-soft)", dark["bg"])
            check(dark["color"] == "rgb(106, 168, 255)", "다크: 구독 띠 글자(--blue-deep)", dark["color"])
            await page.click("#push-settings")
            sheet_bg = await page.eval_on_selector(".ps", "el => getComputedStyle(el).backgroundColor")
            check(sheet_bg == "rgb(23, 23, 28)", "다크: 시트 배경(--card)", sheet_bg)
            await page.keyboard.press("Escape")
            check(not errors, "다크: 콘솔 에러 없음", errors)
            await ctx.close()

            await browser.close()
    finally:
        httpd.shutdown()

    for ok, name, detail in RESULTS:
        if not ok:
            ok_all = False
            print(f"FAIL: {name} — {detail}")
    print(f"\n{sum(1 for r in RESULTS if r[0])}/{len(RESULTS)} checks passed")
    print("RESULT:", "OK" if ok_all else "CHECK")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
