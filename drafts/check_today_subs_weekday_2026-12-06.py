"""평일 히어로 카드(오늘 청약/오늘 상장)에 붙은 내 청약 체크 레이아웃 확인 — 390px.

data.json 은 주말 수집분이라 ipo.subscribe 가 비어 있어, 이 검증에서만
오늘 청약 1건 + 오늘 상장 1건을 채운 응답을 돌려주고 ?date 로 평일을 고정합니다.
(프로덕션·레포 데이터는 손대지 않습니다.)
"""
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

OUT = Path(__file__).resolve().parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8817"
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


async def main():
    data = json.loads((Path(__file__).resolve().parent.parent / "data.json").read_text())
    ipo = data["ipo"]
    today_sub = dict(ipo["upcoming"]["subscribe"][1])  # 다비오 12/9~12/10
    today_sub.update({"period": "2026.12.09~12.10", "closeDate": "2026-12-10",
                      "dayBadge": "청약 1일차"})
    ipo["subscribe"] = [today_sub]
    listing = dict(ipo["upcoming"]["listing"][0])  # 엔키화이트햇 12/11
    listing.update({"hasListing": True, "date": "2026-12-11", "openPrice": "18,500원",
                    "openChange": "+32.1%", "ipoPrice": "14,000원"})
    ipo["listing"] = listing
    patched = json.dumps(data, ensure_ascii=False)

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2,
            is_mobile=True, has_touch=True, user_agent=UA,
            locale="ko-KR", timezone_id="Asia/Seoul", color_scheme="light")

        async def patch(route):
            if "data.json" in route.request.url:
                await route.fulfill(status=200, content_type="application/json",
                                    body=patched)
            else:
                await route.continue_()

        await ctx.route("**/data.json*", patch)
        page = await ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type() == "error" else None)

        await page.goto(BASE + "/?date=2026-12-09", wait_until="networkidle")
        await page.wait_for_timeout(1500)
        info = await page.evaluate("""() => {
          const qa = s => Array.from(document.querySelectorAll(s));
          const h = document.querySelector('#ipo-body .hero');
          return {
            heroes: qa('#ipo-body .hero').length,
            toggles: qa('#ipo-body .my-toggle').length,
            names: qa('#ipo-body .hname').map(e => e.textContent.trim()),
            flags: qa('#ipo-body .flags').map(e => e.textContent.trim()),
            toggleH: qa('#ipo-body .my-toggle').map(e => e.getBoundingClientRect().height),
            heroH: h && h.getBoundingClientRect().height,
            overflow: document.documentElement.scrollWidth > window.innerWidth,
            scrollW: document.documentElement.scrollWidth,
          };
        }""")
        print("== 평일 히어로 ==", info)
        await page.screenshot(path=str(OUT / "today-subs-weekday-1-hero-390.png"))

        await page.locator("#ipo-body .my-toggle").first.click()
        await page.wait_for_timeout(400)
        after = await page.evaluate("""() => ({
          toggle: document.querySelector('#ipo-body .my-toggle')?.textContent,
          store: localStorage.getItem('mydon-my-subs'),
          chip: document.querySelector('.my-chip[data-my-filter="mine"]')?.textContent,
        })""")
        print("== 히어로 체크 ==", after)
        await page.screenshot(path=str(OUT / "today-subs-weekday-2-checked-390.png"))
        print("== 오류 ==", errors)
        await browser.close()


asyncio.run(main())
