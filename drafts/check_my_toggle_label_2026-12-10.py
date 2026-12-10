"""오늘 요약 카드 '내 청약' 토글 라벨/줄바꿈 확인 — 360·375·390·414px.

체크 전(+ 내 청약) / 체크 후(✓ 청약완료) 모두 .hero-acts 가 첫째 줄(.flags 첫 배지)과
같은 줄에 있는지, 토글 버튼 폭이 얼마인지, 두 상태의 폭 차이가 몇 px 인지 잰다.

usage: LD_LIBRARY_PATH=/workspace/work/.chromium-libs/root/usr/lib/x86_64-linux-gnu \
       python3 work/ipo-events-public/drafts/check_my_toggle_label_2026-12-10.py [--url URL]
"""
import asyncio
import functools
import http.server
import json
import socketserver
import sys
import threading
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "drafts"
PORT = 8097
UA = ("Mozilla/5.0 (Linux; Android 14; SM-S911N) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36")

MEASURE = """() => {
  const q = s => document.querySelector(s);
  const box = el => { if (!el) return null; const b = el.getBoundingClientRect();
    return {x: Math.round(b.left), y: Math.round(b.top), w: Math.round(b.width), h: Math.round(b.height)}; };
  const hero = q('#panel-today .hero') || q('.hero');
  if (!hero) return {error: 'no hero'};
  const flags = Array.from(hero.querySelectorAll('.flags > .flag'));
  const acts = hero.querySelector('.hero-acts');
  const tog = hero.querySelector('.my-toggle');
  const sh = hero.querySelector('.card-share');
  const fb = flags.map(f => ({text: f.textContent.trim(), box: box(f)}));
  const ab = box(acts);
  const firstY = fb.length ? fb[0].box.y : null;
  const firstLine = firstY == null ? null : Math.abs(ab.y - firstY) <= 12;
  return {
    label: tog ? tog.textContent.trim() : null,
    aria: tog ? tog.getAttribute('aria-label') : null,
    on: tog ? tog.classList.contains('is-on') : null,
    flags: fb,
    acts: ab,
    toggle: box(tog),
    share: box(sh),
    flagsRowRight: fb.length ? Math.max(...fb.map(f => f.box.x + f.box.w)) : null,
    sameLine: firstLine,
    heroW: Math.round(hero.getBoundingClientRect().width),
    docScrollW: document.documentElement.scrollWidth
  };
}"""


def serve():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


async def main():
    url = f"http://127.0.0.1:{PORT}/index.html?tab=today"
    args = sys.argv[1:]
    if "--url" in args:
        url = args[args.index("--url") + 1]
    else:
        serve()

    results = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for width in (360, 375, 390, 414):
            ctx = await browser.new_context(
                viewport={"width": width, "height": 844}, device_scale_factor=2,
                is_mobile=True, has_touch=True, user_agent=UA,
                locale="ko-KR", timezone_id="Asia/Seoul")
            page = await ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(url, wait_until="networkidle")
            await page.wait_for_timeout(900)
            before = await page.evaluate(MEASURE)
            await page.screenshot(path=str(OUT / f"my-label-{width}-before.png"))
            if before.get("toggle"):
                await page.locator("#panel-today .hero .my-toggle").first.click()
                await page.wait_for_timeout(500)
            after = await page.evaluate(MEASURE)
            await page.screenshot(path=str(OUT / f"my-label-{width}-after.png"))
            # 되돌리기
            if (await page.locator("#panel-today .hero .my-toggle").count()):
                await page.locator("#panel-today .hero .my-toggle").first.click()
                await page.wait_for_timeout(300)
            results[width] = {"before": before, "after": after, "errors": errors}
            await ctx.close()
        await browser.close()
    print(json.dumps(results, ensure_ascii=False, indent=2))


asyncio.run(main())
