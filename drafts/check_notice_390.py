"""로컬 index.html 390px 상단 확인용 스크린샷 + 줄바꿈 측정.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/drafts/check_notice_390.py
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path("work/ipo-events-public/drafts/notice-390-local.png")
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


async def main() -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True, user_agent=UA,
            locale="ko-KR", timezone_id="Asia/Seoul", color_scheme="light")
        page = await ctx.new_page()
        await page.goto("http://127.0.0.1:8099/index.html", wait_until="networkidle")
        await page.wait_for_timeout(1500)
        info = await page.evaluate("""() => {
          const line = document.querySelector('.sched-line');
          const link = document.querySelector('.sched-link');
          const note = document.querySelector('#sched-note');
          const r = el => { const b = el.getBoundingClientRect(); return {w: Math.round(b.width), h: Math.round(b.height), top: Math.round(b.top)}; };
          return {line: r(line), link: r(link), note: r(note), href: link.getAttribute('href'), text: link.textContent.trim()};
        }""")
        print(info)
        await page.screenshot(path=str(OUT), full_page=False)
        print("saved:", OUT)
        await browser.close()


asyncio.run(main())
