"""프로덕션(https://ipo.mydon.kr) 내 청약 체크 확인 — 390px 모바일 뷰포트.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/drafts/check_my_subs_prod_2026-12-05.py
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent
URL = "https://ipo.mydon.kr/?tab=schedule"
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
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)

        r = await page.goto(URL, wait_until="networkidle")
        await page.wait_for_timeout(1500)
        print("HTTP", r.status if r else None)

        state = await page.evaluate("""() => {
          const qa = s => Array.from(document.querySelectorAll(s));
          return {
            asset: document.querySelector('script[src*="app.js"]')?.getAttribute('src'),
            css: document.querySelector('link[href*="styles.css"]')?.getAttribute('href'),
            chips: qa('.my-chip').map(c => ({t: c.textContent, on: c.classList.contains('is-on')})),
            note: document.querySelector('.my-note')?.textContent,
            cards: qa('#schedule-body .sc').length,
            toggles: qa('#schedule-body .my-toggle').length,
            firstToggle: document.querySelector('#sch-subscribe .my-toggle')?.textContent,
            scrollW: document.documentElement.scrollWidth, vw: window.innerWidth,
            cashCard: !!document.querySelector('#cash-card'),
          };
        }""")
        print("== 프로덕션 초기 ==", state)
        await page.screenshot(path=str(OUT / "my-subs-prod-1-all-390.png"), full_page=False)

        first = page.locator("#sch-subscribe .my-toggle").first
        name = await first.evaluate("el => el.closest('.sc').querySelector('.sc-name').textContent")
        await first.click()
        await page.wait_for_timeout(500)
        after = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
          toggle: document.querySelector('#sch-subscribe .my-toggle')?.textContent,
          pressed: document.querySelector('#sch-subscribe .my-toggle')?.getAttribute('aria-pressed'),
          bg: getComputedStyle(document.querySelector('#sch-subscribe .my-toggle')).backgroundColor,
          color: getComputedStyle(document.querySelector('#sch-subscribe .my-toggle')).color,
          store: localStorage.getItem('mydon-my-subs'),
        })""")
        print(f"== 체크 클릭 ({name}) ==", after)
        await page.screenshot(path=str(OUT / "my-subs-prod-2-checked-390.png"), full_page=False)

        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(500)
        mine = await page.evaluate("""() => ({
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => ({t:c.textContent,on:c.classList.contains('is-on')})),
          names: Array.from(document.querySelectorAll('#sch-mine .sc-name')).map(e => e.textContent),
          head: document.querySelector('#schedule-body .sch-h')?.textContent,
          cashCard: !!document.querySelector('#cash-card'),
          scrollW: document.documentElement.scrollWidth, vw: window.innerWidth,
        })""")
        print("== 내 청약 필터 ==", mine)
        await page.screenshot(path=str(OUT / "my-subs-prod-3-mine-390.png"), full_page=False)

        # 새로고침 — 저장 유지 확인
        await page.reload(wait_until="networkidle")
        await page.wait_for_timeout(1500)
        reload = await page.evaluate("""() => ({
          tab: document.querySelector('#tab-schedule')?.getAttribute('aria-selected'),
          chips: Array.from(document.querySelectorAll('.my-chip')).map(c => c.textContent),
          checked: document.querySelectorAll('.my-toggle.is-on').length,
          store: localStorage.getItem('mydon-my-subs'),
        })""")
        print("== 새로고침 후 ==", reload)
        await page.locator('.my-chip[data-my-filter="mine"]').click()
        await page.wait_for_timeout(400)
        await page.screenshot(path=str(OUT / "my-subs-prod-4-reload-mine-390.png"), full_page=False)

        # 다크 모드 프로덕션
        ctx2 = await new_ctx(browser, dark=True)
        p2 = await ctx2.new_page()
        await p2.goto(URL, wait_until="networkidle")
        await p2.wait_for_timeout(1200)
        await p2.locator("#theme-toggle").click()
        await p2.wait_for_timeout(300)
        await p2.locator("#sch-subscribe .my-toggle").first.click()
        await p2.wait_for_timeout(300)
        await p2.screenshot(path=str(OUT / "my-subs-prod-5-dark-390.png"), full_page=False)

        print("== 오류 ==", errors)
        await browser.close()


asyncio.run(main())
