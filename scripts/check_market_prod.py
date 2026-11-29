"""프로덕션(ipo.mydon.kr) 시장 온도계 카드 검증 — 390px 모바일 라이트·다크.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/scripts/check_market_prod.py [출력 폴더]
"""
import asyncio
import json
import sys
from pathlib import Path

from playwright.async_api import async_playwright

URL = "https://ipo.mydon.kr/?tab=insights"
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("downloads")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    result = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for theme in ("light", "dark"):
            ctx = await browser.new_context(
                viewport={"width": 390, "height": 844}, device_scale_factor=2,
                is_mobile=True, has_touch=True, user_agent=UA,
                locale="ko-KR", timezone_id="Asia/Seoul")
            if theme == "dark":
                await ctx.add_init_script("try{localStorage.setItem('mydon-theme','dark')}catch(e){}")
            page = await ctx.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(URL, wait_until="networkidle")
            try:
                await page.wait_for_selector("#market-card:not([hidden])", timeout=15000)
            except Exception:
                pass
            await page.wait_for_timeout(500)
            shot = OUT / f"ipo-prod-market{'-dark' if theme == 'dark' else ''}-390.png"
            await page.screenshot(path=str(shot))
            result[theme] = await page.evaluate(
                "() => { const c=document.getElementById('market-card');"
                " const b=document.getElementById('mk-badge');"
                " return {hidden: c.hidden,"
                "   badge: b.textContent.trim(),"
                "   body: document.getElementById('market-body').innerText.replace(/\\n+/g,' | '),"
                "   height: Math.round(c.getBoundingClientRect().height),"
                "   width: Math.round(c.getBoundingClientRect().width),"
                "   scrollX: document.documentElement.scrollWidth - document.documentElement.clientWidth,"
                "   appJs: [...document.scripts].map(s => s.src).filter(s => s.includes('app.js')),"
                "   css: [...document.styleSheets].map(s => s.href).filter(Boolean).filter(h => h.includes('styles.css'))}; }")
            result[theme]["errors"] = errors
            result[theme]["shot"] = str(shot.resolve())
            await ctx.close()
        await browser.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


asyncio.run(main())
