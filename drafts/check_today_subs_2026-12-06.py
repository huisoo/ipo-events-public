"""오늘 요약 탭 내 청약 체크 로컬 검증 — 390px 모바일 뷰포트.

usage:
  cd work/ipo-events-public && python3 -m http.server 8817 &
  LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
    python3 work/ipo-events-public/drafts/check_today_subs_2026-12-06.py
"""
import asyncio
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8817"
TAG = sys.argv[2] if len(sys.argv) > 2 else "local"
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


async def new_ctx(browser, dark=False):
    return await browser.new_context(
        viewport={"width": 390, "height": 844}, device_scale_factor=2,
        is_mobile=True, has_touch=True, user_agent=UA,
        locale="ko-KR", timezone_id="Asia/Seoul",
        color_scheme="dark" if dark else "light")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await new_ctx(browser)
        page = await ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type() == "error" else None)

        r = await page.goto(BASE + "/", wait_until="networkidle")
        await page.wait_for_timeout(1500)
        print("HTTP", r.status if r else None)

        state = await page.evaluate("""() => {
          const qa = s => Array.from(document.querySelectorAll(s));
          const first = document.querySelector('#ipo-body .my-toggle');
          return {
            asset: document.querySelector('script[src*="app.js"]')?.getAttribute('src'),
            todayToggles: qa('#ipo-body .my-toggle').length,
            todayNames: qa('#ipo-body .wk-name, #ipo-body .hname').map(e => e.textContent.trim()),
            firstToggle: first && first.textContent,
            firstLabel: first && first.getAttribute('aria-label'),
            firstMinH: first && getComputedStyle(first).minHeight,
            scrollW: document.documentElement.scrollWidth, vw: window.innerWidth,
            overflow: document.documentElement.scrollWidth > window.innerWidth,
            heroText: document.querySelector('#ipo-body .flags')?.textContent,
          };
        }""")
        print("== 오늘 요약 초기 ==", state)
        await page.screenshot(path=str(OUT / f"today-subs-{TAG}-1-before-390.png"))

        first = page.locator("#ipo-body .my-toggle").first
        name = await first.evaluate(
            "el => el.closest('.wk-i')?.querySelector('.wk-name')?.textContent "
            "|| el.closest('.hero')?.querySelector('.hname')?.textContent")
        await first.click()
        await page.wait_for_timeout(500)
        after = await page.evaluate("""() => {
          const t = document.querySelector('#ipo-body .my-toggle');
          return {
            toggleText: t && t.textContent,
            pressed: t && t.getAttribute('aria-pressed'),
            bg: t && getComputedStyle(t).backgroundColor,
            color: t && getComputedStyle(t).color,
            store: localStorage.getItem('mydon-my-subs'),
            schedChip: document.querySelector('.my-chip[data-my-filter="mine"]')?.textContent,
          };
        }""")
        print(f"== 오늘 요약에서 체크 ({name.strip() if name else '?'}) ==", after)
        await page.screenshot(path=str(OUT / f"today-subs-{TAG}-2-checked-390.png"))

        # 전체 일정 탭에서 같은 종목이 체크되어 있고 내 청약 필터에 모이는지
        await page.locator('#tab-schedule').click()
        await page.wait_for_timeout(400)
        sched = await page.evaluate("""() => ({
          chip: document.querySelector('.my-chip[data-my-filter="mine"]')?.textContent,
          checked: Array.from(document.querySelectorAll('#schedule-body .my-toggle.is-on'))
                     .map(b => b.closest('.sc')?.querySelector('.sc-name')?.textContent),
        })""")
        print("== 전체 일정 동기화 ==", sched)
        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(400)
        mine = await page.evaluate("""() => ({
          head: document.querySelector('#schedule-body .sch-h')?.textContent,
          names: Array.from(document.querySelectorAll('#sch-mine .sc-name')).map(e => e.textContent),
          scrollW: document.documentElement.scrollWidth, vw: window.innerWidth,
        })""")
        print("== 내 청약 필터 ==", mine)
        await page.screenshot(path=str(OUT / f"today-subs-{TAG}-3-mine-390.png"))

        # 새로고침 — 오늘 요약에서 체크 유지
        await page.goto(BASE + "/", wait_until="networkidle")
        await page.wait_for_timeout(1500)
        reload = await page.evaluate("""() => ({
          checked: Array.from(document.querySelectorAll('#ipo-body .my-toggle.is-on'))
                     .map(b => b.textContent),
          store: localStorage.getItem('mydon-my-subs'),
        })""")
        print("== 새로고침 후 오늘 요약 ==", reload)
        await page.screenshot(path=str(OUT / f"today-subs-{TAG}-4-reload-390.png"))

        # 다크 모드
        ctx2 = await new_ctx(browser, dark=True)
        p2 = await ctx2.new_page()
        await p2.goto(BASE + "/", wait_until="networkidle")
        await p2.wait_for_timeout(1200)
        await p2.locator("#ipo-body .my-toggle").first.click()
        await p2.wait_for_timeout(400)
        await p2.screenshot(path=str(OUT / f"today-subs-{TAG}-5-dark-390.png"))

        print("== 오류 ==", errors)
        await browser.close()


asyncio.run(main())
