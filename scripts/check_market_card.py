"""로컬 market.json 카드 렌더 검증 (390x844 모바일 · 라이트/다크 · 404 상황).

usage: python3 work/ipo-events-public/scripts/check_market_card.py
로컬 HTTP 로 띄워 확인합니다(fetch 가 막히지 않게). 스크린샷은 저장소 루트에 남깁니다.
"""
import asyncio
import http.server
import json
import socket
import threading
from functools import partial
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")


def serve():
    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port


async def main():
    server, port = serve()
    base = f"http://127.0.0.1:{port}/"
    results = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for theme in ("light", "dark"):
            ctx = await browser.new_context(
                viewport={"width": 390, "height": 844}, device_scale_factor=2,
                is_mobile=True, has_touch=True, user_agent=UA,
                locale="ko-KR", timezone_id="Asia/Seoul")
            page = await ctx.new_page()
            errors = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            if theme == "dark":
                await ctx.add_init_script("try{localStorage.setItem('mydon-theme','dark')}catch(e){}")
            await page.goto(base + "?tab=insights", wait_until="networkidle")
            await page.wait_for_selector("#market-card:not([hidden])", timeout=8000)
            await page.wait_for_timeout(400)

            box = await page.locator("#market-card").bounding_box()
            order = await page.evaluate(
                "() => { const c=document.getElementById('market-card');"
                " const w=document.querySelector('.insight-weekly');"
                " return !!(c && w && (c.compareDocumentPosition(w) & Node.DOCUMENT_POSITION_FOLLOWING)); }")
            metrics = await page.evaluate(
                "() => ({scrollW: document.documentElement.scrollWidth,"
                " clientW: document.documentElement.clientWidth,"
                " cardW: document.getElementById('market-card').getBoundingClientRect().width,"
                " badge: document.getElementById('mk-badge').textContent.trim(),"
                " body: document.getElementById('market-body').innerText.replace(/\\n+/g,' | '),"
                " overflowing: [...document.querySelectorAll('#market-card *')]"
                "   .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.className || e.tagName)})")
            shot = ROOT / f"preview-mobile-market{'-dark' if theme == 'dark' else ''}.png"
            await page.screenshot(path=str(shot))
            results[theme] = {"card_box": box, "above_weekly": order, **metrics,
                              "errors": errors, "shot": str(shot)}
            await ctx.close()

        # market.json 이 없을 때 — 카드가 숨고 다른 카드가 그 자리를 메우는지
        (ROOT / "market.json").rename(ROOT / "market.json.bak")
        try:
            ctx = await browser.new_context(viewport={"width": 390, "height": 844},
                                           is_mobile=True, has_touch=True, user_agent=UA,
                                           locale="ko-KR", timezone_id="Asia/Seoul")
            page = await ctx.new_page()
            await page.goto(base + "?tab=insights", wait_until="networkidle")
            await page.wait_for_timeout(1500)
            results["missing"] = {
                "card_hidden": await page.evaluate(
                    "() => document.getElementById('market-card').hidden"),
                "weekly_top": await page.locator(".insight-weekly").bounding_box(),
            }
            await page.screenshot(path=str(ROOT / "preview-mobile-market-missing.png"))
            await ctx.close()
        finally:
            (ROOT / "market.json.bak").rename(ROOT / "market.json")
        await browser.close()
    server.shutdown()
    print(json.dumps(results, ensure_ascii=False, indent=2))


asyncio.run(main())
