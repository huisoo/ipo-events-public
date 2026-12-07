"""내 청약 체크 기능 로컬 확인 — 390px 모바일 뷰포트.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/drafts/check_my_subs_2026-12-05.py
"""
import asyncio
import functools
import http.server
import socketserver
import threading
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "drafts"
PORT = 8099
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


async def ctx_new(browser, dark=False):
    return await browser.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=2,
        is_mobile=True, has_touch=True, user_agent=UA,
        locale="ko-KR", timezone_id="Asia/Seoul",
        color_scheme="dark" if dark else "light")


async def main():
    httpd = serve()
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await ctx_new(browser)
        page = await ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)

        await page.goto(f"http://127.0.0.1:{PORT}/index.html?tab=schedule", wait_until="networkidle")
        await page.wait_for_timeout(1200)

        info = await page.evaluate("""() => {
          const q = s => document.querySelector(s);
          const qa = s => Array.from(document.querySelectorAll(s));
          const box = el => { if(!el) return null; const b = el.getBoundingClientRect();
            return {x:Math.round(b.left), y:Math.round(b.top), w:Math.round(b.width), h:Math.round(b.height)}; };
          const cards = qa('#schedule-body .sc').map(c => ({
            name: c.querySelector('.sc-name')?.textContent,
            top: box(c.querySelector('.sc-top')),
            acts: box(c.querySelector('.sc-acts')),
            toggle: box(c.querySelector('.my-toggle')),
            toggleText: c.querySelector('.my-toggle')?.textContent,
            topH: box(c.querySelector('.sc-top'))?.h,
          }));
          return {
            chips: qa('.my-chip').map(c => ({t: c.textContent, on: c.classList.contains('is-on')})),
            note: q('.my-note')?.textContent,
            cardCount: cards.length,
            cards,
            docScrollW: document.documentElement.scrollWidth,
            viewportW: window.innerWidth,
          };
        }""")
        print("== 초기 전체 일정 ==")
        print("chips:", info["chips"])
        print("note:", info["note"])
        print("scrollW/viewportW:", info["docScrollW"], info["viewportW"])
        for c in info["cards"]:
            print(f"  {c['name']!r:28} top={c['top']} acts={c['acts']} toggle={c['toggle']} '{c['toggleText']}'")
        await page.screenshot(path=str(OUT / "my-subs-1-all-390.png"), full_page=False)

        # 첫 청약 카드 체크
        first = page.locator("#sch-subscribe .my-toggle").first
        name = await first.evaluate("el => el.closest('.sc').querySelector('.sc-name').textContent")
        await first.click()
        await page.wait_for_timeout(400)
        print("== 체크 후 ==", name)
        after = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
          firstToggle: document.querySelector('#sch-subscribe .my-toggle')?.textContent,
          pressed: document.querySelector('#sch-subscribe .my-toggle')?.getAttribute('aria-pressed'),
          store: localStorage.getItem('mydon-my-subs'),
          focused: document.activeElement?.className,
        })""")
        print(after)
        await page.screenshot(path=str(OUT / "my-subs-2-checked-390.png"), full_page=False)

        # 내 청약 필터
        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(400)
        mine = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => ({t:c.textContent,on:c.classList.contains('is-on')})),
          names: Array.from(document.querySelectorAll('#sch-mine .sc-name')).map(e => e.textContent),
          head: document.querySelector('#schedule-body .sch-h')?.textContent,
          cash: !!document.querySelector('#cash-card'),
          note: document.querySelector('.my-note')?.textContent,
          url: location.search,
        })""")
        print("== 내 청약 필터 ==", mine)
        await page.screenshot(path=str(OUT / "my-subs-3-mine-390.png"), full_page=False)

        # 새로고침 후 유지
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(1200)
        persist = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
          tabs: document.querySelector('#tab-schedule').getAttribute('aria-selected'),
          checked: Array.from(document.querySelectorAll('.my-toggle.is-on')).length,
        })""")
        print("== 새로고침 후 ==", persist)
        # 새로고침하면 탭은 URL 로 돌아간다(?tab=schedule 유지)
        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(300)
        await page.screenshot(path=str(OUT / "my-subs-4-reload-mine-390.png"), full_page=False)

        # 0건 빈 상태 (새 컨텍스트 = 저장값 없음)
        ctx2 = await ctx_new(browser)
        p2 = await ctx2.new_page()
        await p2.goto(f"http://127.0.0.1:{PORT}/index.html?tab=schedule", wait_until="networkidle")
        await p2.wait_for_timeout(1000)
        await p2.locator('.my-chip[data-my-filter="mine"]').click()
        await p2.wait_for_timeout(300)
        empty = await p2.evaluate("""() => ({
          text: document.querySelector('.my-empty')?.innerText,
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
        })""")
        print("== 0건 빈 상태 ==", empty)
        await p2.screenshot(path=str(OUT / "my-subs-5-empty-390.png"), full_page=False)

        # 다크 모드 — 실제 토글을 눌러 html[data-theme] 와 저장값을 함께 바꿉니다.
        ctx3 = await ctx_new(browser, dark=True)
        p3 = await ctx3.new_page()
        await p3.goto(f"http://127.0.0.1:{PORT}/index.html?tab=schedule", wait_until="networkidle")
        await p3.wait_for_timeout(1000)
        await p3.locator("#theme-toggle").click()
        await p3.wait_for_timeout(300)
        await p3.locator("#sch-subscribe .my-toggle").first.click()
        await p3.wait_for_timeout(300)
        await p3.locator('.my-chip[data-my-filter="mine"]').click()
        await p3.wait_for_timeout(300)
        await p3.screenshot(path=str(OUT / "my-subs-6-dark-mine-390.png"), full_page=False)
        await p3.locator('.my-chip[data-my-filter="all"]').click()
        await p3.wait_for_timeout(300)
        await p3.screenshot(path=str(OUT / "my-subs-7-dark-all-390.png"), full_page=False)

        # localStorage 가 막힌 환경(사생활 모드) — 오류 없이 이번 화면에서만 체크
        ctx4 = await ctx_new(browser)
        await ctx4.add_init_script("""
          Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('blocked', 'SecurityError'); }
          });
        """)
        p4 = await ctx4.new_page()
        e4 = []
        p4.on("pageerror", lambda e: e4.append(str(e)))
        await p4.goto(f"http://127.0.0.1:{PORT}/index.html?tab=schedule", wait_until="networkidle")
        await p4.wait_for_timeout(1000)
        await p4.locator("#sch-subscribe .my-toggle").first.click()
        await p4.wait_for_timeout(300)
        print("== localStorage 차단 ==", await p4.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
          toggle: document.querySelector('#sch-subscribe .my-toggle')?.textContent,
        })"""), "errors:", e4)

        # 저장값이 깨졌을 때 — 빈 상태로 조용히 시작
        ctx5 = await ctx_new(browser)
        p5 = await ctx5.new_page()
        e5 = []
        p5.on("pageerror", lambda e: e5.append(str(e)))
        await p5.goto(f"http://127.0.0.1:{PORT}/index.html?tab=schedule", wait_until="networkidle")
        await p5.evaluate("() => localStorage.setItem('mydon-my-subs', '{broken')")
        await p5.reload(wait_until="networkidle")
        await p5.wait_for_timeout(1000)
        print("== 깨진 저장값 ==", await p5.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
        })"""), "errors:", e5)

        print("== 콘솔/페이지 오류 ==", errors)
        await browser.close()
    httpd.shutdown()


asyncio.run(main())
