"""Run with python tests/check_weekly_share.py (Playwright + Chromium required)."""

import functools
import http.server
import json
import os
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "data.json").read_text())
ROWS = [
    {"name": "예제바이오", "start": "2026-12-08", "end": "2026-12-09", "refund": "2026-12-11",
     "price": "확정 20,000원", "minShares": 10, "brokers": "가 증권 · 나 증권"},
    {"name": "예제테크", "start": "2026-12-09", "end": "2026-12-10",
     "price": "희망 13,000~16,000원", "brokers": "다 증권"},
    {"name": "다다음주", "start": "2026-12-15", "end": "2026-12-16", "price": "확정 11,000원"},
]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check(browser, base):
    context = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    fixture = {**FIXTURE, "ipo": {**FIXTURE["ipo"], "upcoming": {"subscribe": ROWS, "listing": []}}}
    page.route("**/data.json*", lambda route: route.fulfill(json=fixture))
    page.route("https://**/*", lambda route: route.abort())
    page.add_init_script("""
        window.testFlow = {shared: null, copied: null, images: true, mode: 'share', pngReady: false, lines: []};
        const oldBlob = HTMLCanvasElement.prototype.toBlob;
        HTMLCanvasElement.prototype.toBlob = function(cb, ...opts) {
          return oldBlob.call(this, blob => { cb(blob); testFlow.pngReady = !!blob; }, ...opts);
        };
        const oldText = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function(text, ...args) {
          testFlow.lines.push(text);
          return oldText.call(this, text, ...args);
        };
        Object.defineProperty(navigator, 'clipboard', { value: {
          writeText: text => { testFlow.copied = text; return Promise.resolve(); }
        }});
        Object.defineProperty(navigator, 'canShare', { value: p => testFlow.images && !!p.files });
        Object.defineProperty(navigator, 'share', {configurable: true, value: p => {
          testFlow.shared = {text:p.text, files:p.files?.map(f => ({type:f.type,size:f.size,name:f.name}))};
          if (testFlow.mode === 'cancel') return Promise.reject(new DOMException('cancelled', 'AbortError'));
          if (testFlow.mode === 'reject') return Promise.reject(new Error('error'));
          return Promise.resolve();
        }});
    """)
    page.goto(f"{base}/?date=2026-12-06")
    preview = page.locator("#hero-weekend")
    preview.locator("#share-week").wait_for()
    page.wait_for_function("testFlow.pngReady")
    assert preview.locator(".wk-name").all_text_contents() == ["예제바이오", "예제테크"]
    assert preview.locator("#share-week").inner_text() == "다음 주 청약표 공유"
    assert preview.evaluate("""el => el.querySelector('.wk-note')
        .compareDocumentPosition(el.querySelector('#share-week')) & Node.DOCUMENT_POSITION_FOLLOWING""")
    assert page.locator("#share").is_hidden()
    assert preview.locator(".wk-actions button").count() == 1
    assert "다음 주 청약표" in page.evaluate("testFlow.lines")
    assert not any("가족" in line for line in page.evaluate("testFlow.lines"))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    preview.locator("#share-week").click()
    share = page.evaluate("testFlow.shared")
    assert "[다음 주 청약표]" in share["text"] and "가족" not in share["text"]
    assert "tab=schedule" in share["text"] and "utm_content=weekly_ipo" in share["text"]
    assert share["files"][0]["type"] == "image/png" and share["files"][0]["size"] > 1000
    assert share["files"][0]["name"].endswith("2026-12-07.png")

    page.evaluate("testFlow.images = false; testFlow.mode = 'cancel'; testFlow.copied = null")
    preview.locator("#share-week").click()
    txt = page.evaluate("testFlow.shared.text")
    assert "100,000원" in txt and "약 80,000원 (10주 추정)" in txt and "환불 미정" in txt
    assert "다다음주" not in txt and page.evaluate("testFlow.copied") is None

    page.evaluate("testFlow.mode = 'reject'")
    preview.locator("#share-week").click()
    page.wait_for_function("testFlow.copied !== null")
    assert page.evaluate("testFlow.copied") == txt

    page.evaluate("Object.defineProperty(navigator, 'share', {value: undefined}); testFlow.copied = null")
    preview.locator("#share-week").click()
    page.wait_for_function("testFlow.copied !== null")
    assert page.evaluate("testFlow.copied") == txt

    page.goto(f"{base}/?date=2026-12-05")
    page.locator("#hero-weekend #share-week").wait_for()
    assert page.locator("#share").is_hidden()
    assert page.locator("#hero-weekend .wk-name").all_text_contents() == ["예제바이오", "예제테크"]

    page.goto(f"{base}/?date=2026-12-07")
    page.locator("#share").wait_for()
    assert page.locator("#share .share-btn").count() == 2
    assert page.locator("#hero-weekend, #share-week, #save-week").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")

    page.goto(f"{base}/?date=2026-12-07&tab=schedule&utm_content=weekly_ipo")
    page.locator("#panel-schedule").wait_for()
    assert page.locator("#panel-today").is_hidden()

    page.goto(f"{base}/?date=2026-12-20")
    page.locator("#wk-empty").wait_for()
    assert page.locator("#share-week").count() == 0 and page.locator("#share").is_hidden()
    assert not errors, errors
    context.close()


def main():
    handler = functools.partial(Quiet, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as play:
                binary = os.environ.get("CHROMIUM_EXECUTABLE")
                browser = play.chromium.launch(**({"executable_path": binary} if binary else {}))
                check(browser, f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
    print("Weekly share checks passed (390px, weekends only, PNG and copy, weekday regression, empty).")


if __name__ == "__main__":
    main()
