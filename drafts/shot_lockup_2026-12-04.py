"""보호예수 캘린더 블로그용 390px 스크린샷 2장.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/drafts/shot_lockup_2026-12-04.py
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

OUT_DIR = Path("work/ipo-events-public/drafts/screenshots-2026-12-04")
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True, user_agent=UA,
            locale="ko-KR", timezone_id="Asia/Seoul",
            color_scheme="light")
        page = await ctx.new_page()

        # 1) 전체 일정 > 보호예수 해제
        await page.goto("https://ipo.mydon.kr/?tab=schedule&view=lockup",
                        wait_until="networkidle")
        await page.wait_for_selector("#panel-schedule", state="visible", timeout=15000)
        await page.wait_for_timeout(1800)
        # 헤더 + 탭 + 세그먼트 + 목록 첫 부분이 한 화면에 오도록 살짝 스크롤
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(300)
        p1 = OUT_DIR / "lockup-390-2026-12-04.png"
        await page.screenshot(path=str(p1), full_page=False)
        print("saved:", p1)

        # 2) 종목 상세 — 엔키화이트햇 보호예수 카드
        await page.goto("https://ipo.mydon.kr/ipo/enkihwaiteuhaet/",
                        wait_until="networkidle")
        card = page.locator(".lkc").first
        await card.scroll_into_view_if_needed()
        await page.wait_for_timeout(800)
        # 카드 위쪽에 제목이 조금 보이도록 살짝 위로
        await page.evaluate("window.scrollBy(0, -70)")
        await page.wait_for_timeout(300)
        p2 = OUT_DIR / "stock-lockup-390-2026-12-04.png"
        await page.screenshot(path=str(p2), full_page=False)
        print("saved:", p2)

        await browser.close()


asyncio.run(main())
