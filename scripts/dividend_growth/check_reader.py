"""Local, headless checks for the offline report. Never uses a browser profile."""

import os
import sys
from pathlib import Path

from build_report import CASES, DEST, PDFTITLE
from common import OUT
from playwright.sync_api import sync_playwright

TEMP = OUT / "tmp/pdfs"
TEMP.mkdir(parents=True, exist_ok=True)


def run(url=None, preview=False):
    (DEST / "pdf").mkdir(exist_ok=True)
    with sync_playwright() as p:
        chrome = (
            Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
            / "Google/Chrome/Application/chrome.exe"
        )
        kw = {"executable_path": str(chrome)} if chrome.exists() else {}
        b = p.chromium.launch(headless=True, **kw)
        t = b.new_page(viewport={"width": 1340, "height": 1000})
        failures = []
        t.on("pageerror", lambda e: failures.append(str(e)))
        t.goto(url or (DEST / "report.html").as_uri(), wait_until="load")
        t.wait_for_selector('body[data-ready="1"]', timeout=8000)
        assert not failures, failures
        assert t.locator("#rows tr").count() == len(CASES)
        assert t.locator("#curve path").count() == 5
        assert (
            "137.81%" in t.locator("#cursor").inner_text()
            and "151.09%" in t.locator("#cursor").inner_text()
        )
        if not url:
            t.screenshot(path=TEMP / "desktop.png")
            t.emulate_media(media="print")
            t.evaluate("printing=true;chart()")
            checks = t.evaluate("""() => [...document.querySelectorAll('.page')].map(p=>{
            const foot=p.querySelector('.foot').getBoundingClientRect();
            const end= Math.max(...[...p.children].filter(x=>!x.classList.contains('foot')).map(x=>x.getBoundingClientRect().bottom));
            return [Math.round(foot.top-end), Math.round(p.scrollWidth-p.clientWidth),
             ...[...p.querySelectorAll('.scroll')].map(k=>Math.round(k.scrollWidth-k.clientWidth))]})""")
            print("footer gap, width overruns", checks)
            t.pdf(
                path=DEST / "pdf" / PDFTITLE,
                prefer_css_page_size=True,
                print_background=True,
                tagged=True,
                display_header_footer=False,
            )
            if not preview:
                assert all(g[0] >= 9 and max(g[1:]) == 0 for g in checks), checks
            t.emulate_media(media="screen")
            t.evaluate("printing=false;chart()")
        t.select_option("#measure", "dd")
        t.locator("#range").evaluate("(t)=>{t.value=0;t.dispatchEvent(new Event('input'))}")
        assert "2021-10-15" in t.inner_text("#cursor") and "回撤" in t.inner_text("#cursor")
        t.select_option("#period", "earlier")
        assert "2021-10-14" in t.inner_text("#cursor")
        assert t.locator("#curve path").count() == 4
        t.select_option("#scenario", "personal200")
        assert "17.24%" in t.inner_text("#tableDesc")
        assert t.locator("#rows tr").count() == len(CASES) - 1
        t.select_option("#tablePeriod", "earlier")
        t.select_option("#sortBy", "dd")
        t.select_option("#scenario", "fixed")
        t.locator("#rows a").filter(has_text="同时要求归母和合并").first.click()
        assert t.input_value("#chartChoice") == "parent_dual"
        assert t.input_value("#period") == "earlier"
        for w in [1010, 810, 736, 390, 320]:
            t.set_viewport_size({"width": w, "height": 860})
            t.evaluate("window.scrollTo({top:0,behavior:'instant'});chart()")
            assert t.evaluate("document.documentElement.scrollWidth<=window.innerWidth"), w
            assert not t.locator('#curve path[d*="NaN"]').count()
            if w == 390 and not url:
                t.screenshot(path=TEMP / "mobile.png")
        # The line endpoints and dropdowns should match the independently computed tables.
        t.set_viewport_size({"width": 1200, "height": 900})
        t.select_option("#measure", "cum")
        for period in ("main", "earlier"):
            t.select_option("#period", period)
            assert t.evaluate("""()=>Object.entries(D.paths[el('period').value].equity).every(([k,v])=>
                v.length===D.paths[el('period').value].days.length && v.every(y=>Number.isFinite(y)&&y>0))""")
            for k in ("dual_wide", "no_growth", "cash_cover", "n20", "yield15"):
                t.select_option("#chartChoice", k)
                assert t.evaluate("""()=>{const k=el('chartChoice').value;
                const a=D.matrix[el('period').value].fixed.find(r=>r.case===k);
                return Math.abs(D.paths[el('period').value].equity[k].at(-1)/1000000-1-a.cum)<.000001}""")
        for k in ("personal0", "personal200", "personal300", "fixed1", "fixed3", "fixed5", "fixed"):
            t.select_option("#scenario", k)
            assert t.locator("#rows tr").count() == len(CASES) - (k != "fixed")
        assert not failures, failures
        print("passed offline controls, curves and narrow widths", len(CASES))
        b.close()


if __name__ == "__main__":
    run(
        next((s for s in sys.argv[1:] if s.startswith("http://127.0.0.1:")), None),
        "--preview" in sys.argv,
    )
