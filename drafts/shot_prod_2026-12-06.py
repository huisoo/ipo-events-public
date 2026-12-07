"""프로덕션(https://ipo.mydon.kr) 확인 + 390px 스크린샷 — 2026-12-06.

1) 오늘 요약 카드에서 내 청약 체크 → ✓ 청약완료 / 전체 일정 '✓ 내 청약 1' 동기화
2) 전체 일정 '내 청약' 필터 화면
3) 인사이트 탭 화면
usage:
  LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
    python3 work/ipo-events-public/drafts/shot_prod_2026-12-06.py
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent
BASE = "https://ipo.mydon.kr"
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True, user_agent=UA,
            locale="ko-KR", timezone_id="Asia/Seoul", color_scheme="light")
        page = await ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type() == "error" else None)

        r = await page.goto(BASE + "/", wait_until="networkidle")
        await page.wait_for_timeout(1800)
        print("HTTP", r.status if r else None)
        init = await page.evaluate("""() => ({
          asset: document.querySelector('script[src*="app.js"]')?.getAttribute('src'),
          css: document.querySelector('link[href*="styles.css"]')?.getAttribute('href'),
          notice: document.querySelector('.sched-link')?.getAttribute('href'),
          todayToggles: document.querySelectorAll('#ipo-body .my-toggle').length,
          firstToggle: document.querySelector('#ipo-body .my-toggle')?.textContent,
          overflow: document.documentElement.scrollWidth > window.innerWidth,
        })""")
        print("== 프로덕션 초기 ==", init)
        await page.screenshot(path=str(OUT / "prod-2026-12-06-1-today-before-390.png"))

        first = page.locator("#ipo-body .my-toggle").first
        name = await first.evaluate(
            "el => el.closest('.wk-i')?.querySelector('.wk-name')?.textContent "
            "|| el.closest('.hero')?.querySelector('.hname')?.textContent")
        await first.click()
        await page.wait_for_timeout(500)
        after = await page.evaluate("""() => {
          const t = document.querySelector('#ipo-body .my-toggle');
          return {
            toggle: t && t.textContent, pressed: t && t.getAttribute('aria-pressed'),
            bg: t && getComputedStyle(t).backgroundColor,
            store: localStorage.getItem('mydon-my-subs'),
            chip: document.querySelector('.my-chip[data-my-filter="mine"]')?.textContent,
            overflow: document.documentElement.scrollWidth > window.innerWidth,
          };
        }""")
        print(f"== 오늘 요약 체크 ({name.strip() if name else '?'}) ==", after)
        await page.screenshot(path=str(OUT / "prod-2026-12-06-2-today-checked-390.png"))

        await page.locator('#tab-schedule').click()
        await page.wait_for_timeout(500)
        sync = await page.evaluate("""() => ({
          chip: document.querySelector('.my-chip[data-my-filter="mine"]')?.textContent,
          checked: Array.from(document.querySelectorAll('#schedule-body .my-toggle.is-on'))
                     .map(b => b.closest('.sc')?.querySelector('.sc-name')?.textContent),
        })""")
        print("== 전체 일정 동기화 ==", sync)
        await page.screenshot(path=str(OUT / "prod-2026-12-06-3-schedule-390.png"))

        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(500)
        mine = await page.evaluate("""() => ({
          head: document.querySelector('#schedule-body .sch-h')?.textContent,
          names: Array.from(document.querySelectorAll('#sch-mine .sc-name')).map(e => e.textContent),
          overflow: document.documentElement.scrollWidth > window.innerWidth,
        })""")
        print("== 내 청약 필터 ==", mine)
        await page.screenshot(path=str(OUT / "prod-2026-12-06-4-mine-390.png"))

        await page.locator('#tab-insights').click()
        await page.wait_for_timeout(1800)
        ins = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('#panel-insights .inf-chip, #panel-insights .chip'))
                   .map(c => c.textContent).slice(0, 8),
          rows: document.querySelectorAll('#panel-insights li').length,
          head: document.querySelector('#panel-insights .sch-h, #panel-insights h2')?.textContent,
          overflow: document.documentElement.scrollWidth > window.innerWidth,
        })""")
        print("== 인사이트 ==", ins)
        await page.screenshot(path=str(OUT / "prod-2026-12-06-5-insights-390.png"))

        # 다크 모드 오늘 요약
        ctx2 = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True, user_agent=UA,
            locale="ko-KR", timezone_id="Asia/Seoul", color_scheme="dark")
        p2 = await ctx2.new_page()
        await p2.goto(BASE + "/", wait_until="networkidle")
        await p2.wait_for_timeout(1600)
        await p2.locator("#ipo-body .my-toggle").first.click()
        await p2.wait_for_timeout(400)
        await p2.screenshot(path=str(OUT / "prod-2026-12-06-6-today-dark-390.png"))

        print("== 오류 ==", errors)
        await browser.close()


asyncio.run(main())
