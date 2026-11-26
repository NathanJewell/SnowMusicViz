"""Run index.html's own offline analyser on wav files in headless Chromium.
usage: harness.py INDEX_HTML OUT_DIR WAV [WAV...]  (env OVR='{"k":v}' for settings overrides)"""
import sys, os, json, asyncio, pathlib
from playwright.async_api import async_playwright
CHROME = os.path.expanduser("~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome")
index, outdir, wavs = sys.argv[1], sys.argv[2], sys.argv[3:]
ovr = json.loads(os.environ.get("OVR", "{}")); genre = os.environ.get("GENRE", "")
os.makedirs(outdir, exist_ok=True)
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROME, args=["--autoplay-policy=no-user-gesture-required", "--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        pg = await b.new_page()
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        html = pathlib.Path(index).read_bytes()
        files = {"/" + os.path.basename(w): w for w in wavs}
        async def route(r):
            path = "/" + r.request.url.split("/", 3)[3].split("?")[0]
            if path == "/" or path == "/index.html": await r.fulfill(body=html, content_type="text/html")
            elif path in files: await r.fulfill(body=pathlib.Path(files[path]).read_bytes(), content_type="audio/wav")
            else: await r.fulfill(status=404, body="")
        await pg.route("http://snow.test/**", route)
        await pg.goto("http://snow.test/index.html"); await pg.wait_for_timeout(800)
        if errs: print("PAGE ERRORS:", errs[:3])
        for w in wavs:
            name = os.path.splitext(os.path.basename(w))[0]
            res = await pg.evaluate("""async ([u, ovr, g]) => { const ab = await (await fetch(u)).arrayBuffer();
                if (g) ovr = { ...GENRES[g], ...ovr };
                const r = await window.__offlineAnalyze(ab, ovr, 1, { allSources: true });
                return JSON.stringify({ events: r.events, rows: r.rows, cols: r.cols, srcRows: r.srcRows, srcCols: r.srcCols, cands: r.cands, extra: r.extra || null }); }""",
                ["http://snow.test/" + os.path.basename(w), ovr, genre])
            pathlib.Path(f"{outdir}/{name}.json").write_text(res); print("done", name, flush=True)
        await b.close()
asyncio.run(main())
