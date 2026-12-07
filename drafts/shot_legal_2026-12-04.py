import asyncio, subprocess, time, sys, os
from playwright.async_api import async_playwright

ROOT = "/workspace/work/ipo-events-public"
OUT = "/workspace/tool-results/legal-pages"

async def main():
    os.makedirs(OUT, exist_ok=True)
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8765", "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch()
            for label, w, h in [("m390", 390, 900), ("d1280", 1280, 900)]:
                pg = await b.new_page(viewport={"width": w, "height": h}, device_scale_factor=2)
                for path, name in [("/about/", "about"), ("/privacy/", "privacy")]:
                    await pg.goto(f"http://127.0.0.1:8765{path}", wait_until="networkidle")
                    await pg.screenshot(path=f"{OUT}/{name}-{label}-top.png")
                    await pg.screenshot(path=f"{OUT}/{name}-{label}-full.png", full_page=True)
                    # footer height/overflow check
                    info = await pg.evaluate("""() => {
                      const f = document.querySelector('.foot-nav');
                      const links = [...document.querySelectorAll('.foot-nav a')].map(a => a.getBoundingClientRect());
                      const rows = new Set(links.map(r => Math.round(r.top)));
                      return {rows: rows.size, height: Math.round(f.getBoundingClientRect().height),
                              overflowX: document.documentElement.scrollWidth > window.innerWidth};
                    }""")
                    print(name, label, info)
                # footer on home page and one ipo page
                for path, name in [("/", "home"), ("/ipo/dabio/", "ipo")]:
                    await pg.goto(f"http://127.0.0.1:8765{path}", wait_until="networkidle")
                    await pg.evaluate("document.querySelector('#foot')?.removeAttribute('hidden')")
                    el = await pg.query_selector(".foot")
                    if el:
                        await el.scroll_into_view_if_needed()
                        await el.screenshot(path=f"{OUT}/foot-{name}-{label}.png")
                    info = await pg.evaluate("""() => {
                      const nav = document.querySelector('.foot-nav');
                      if(!nav) return {nav:false};
                      const links = [...nav.querySelectorAll('a')].map(a => a.getBoundingClientRect());
                      const rows = new Set(links.map(r => Math.round(r.top)));
                      return {nav:true, rows:rows.size, overflowX: document.documentElement.scrollWidth > window.innerWidth};
                    }""")
                    print("foot", name, label, info)
                await pg.close()
            await b.close()
    finally:
        srv.terminate()

asyncio.run(main())
