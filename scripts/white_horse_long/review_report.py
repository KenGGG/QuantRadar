"""Local browser parity checks for the packaged study. No network outside loopback."""

from __future__ import annotations

import hashlib
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from .dossier import FOLDERS, INCOME, LABEL, OUT, PUB, read

URL = "http://127.0.0.1:7242/assets/" + LABEL + "/"
CHECK = """() => {
const out = [], set = (id,v) => {const el=document.getElementById(id);el.value=v;el.dispatchEvent(new Event('change'));};
for(const s of Array.from(document.querySelector('#sample').options,x=>x.value)){
 set('sample',s);
 for(const rule of Array.from(document.querySelector('#rule').options)){
  set('rule',rule.value);
  for(const f of ['W','B','M','Q']){
   for(const n of ['5','3','2']){
    document.querySelector('#matrix [data-n="'+n+'"][data-f="'+f+'"]').click();
    const row=Array.from(document.querySelectorAll('#kpis strong'),x=>x.textContent);
    if(!document.querySelector('#matrix [aria-pressed=true]')||document.querySelectorAll('#curve polyline').length!==3)throw new Error('Missing curve');
    out.push([s,rule.value+'-'+n+'-'+f+'-strict',row[0],row[1],row[3]]);
   }
  }
 }
}
return out;
}"""


def check(http=True):
    path = URL + "report.html" if http else (PUB / "report.html").as_uri()
    errors = []
    if http:
        for asset in sorted(PUB.iterdir()):
            if asset.suffix not in (".html", ".json", ".csv", ".md", ".zip"):
                continue
            with urlopen(URL + asset.name, timeout=20) as f:
                assert f.status == 200
                assert hashlib.sha256(f.read()).digest() == hashlib.sha256(asset.read_bytes()).digest(), (
                    asset.name
                )
    with sync_playwright() as w:
        browser = w.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1320, "height": 970})
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on(
            "request",
            lambda req: errors.append(req.url)
            if not req.url.startswith(("file:", "http://127.0.0.1:7242/", "data:"))
            else None,
        )
        page.goto(path, wait_until="load")
        output = page.evaluate(CHECK)
        assert len(output) == len(FOLDERS) * 108
        assert len({(v[0], v[1]) for v in output}) == len(output)
        expected = {k: read(OUT / (k + ".json"))["grid"] for k in FOLDERS}
        for sample, key, cagr, dd, count in output:
            r = expected[sample][key]
            for value, k in ((cagr, "cagr"), (dd, "dd")):
                assert abs(float(value.replace("−", "-").strip("%")) - r[k]) < 0.00501, (sample, key, k)
            assert int(count) == r["tickets"]
        for period in INCOME:
            page.select_option("#incomePeriod", period)
            for mode in ("legacy", "strict"):
                page.select_option("#book", mode)
                amount = read(OUT / (period + "_factor.json"))[mode]["total"] / 1e4
                assert abs(float(page.locator("#pnl").inner_text().split(" ")[0]) - amount) < 0.00501
                assert page.locator(".profit").count() == 13
        for key in ("sector_only", "defensive", "expanded"):
            page.select_option("#residual", key)
            assert page.locator("#ic tbody tr").count() == 8
        page.select_option("#sample", "main")
        page.locator('#heat [data-c="20"][data-h="91"]').click()
        assert "18.63%" in page.locator("#heatSummary").inner_text()
        page.locator("#ddBtn").click()
        assert "回撤" in page.locator("#chartTitle").inner_text()
        page.locator("#pointer").focus()
        page.keyboard.press("Home")
        assert "2015-12-31" in page.locator("#readout").inner_text()
        assert "0.00%" in page.locator("#readout").inner_text()
        for width in (1320, 980, 768, 390, 320):
            page.set_viewport_size({"width": width, "height": 970})
            page.goto(path)
            page.evaluate("() => document.querySelectorAll('details').forEach(d=>d.open=true)")
            page.evaluate("()=>new Promise(res=>requestAnimationFrame(()=>requestAnimationFrame(res)))")
            clipping = page.evaluate("""() => [...document.querySelectorAll('body,main,section,.pad,.selectors,.card,.kpis,.facts,.profit')]
                .filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>x.id||x.className||x.tagName)""")
            assert not clipping, (width, clipping)
            assert page.locator('#heat button[aria-pressed="true"]').is_visible()
            page.evaluate("window.scrollTo(0,0)")
            page.screenshot(path=str(PUB.parent / f"report-{width}.png"))
            if width in (390, 1320):
                page.locator("#money").screenshot(path=str(PUB.parent / f"income-{width}.png"))
                page.locator("#thermo").screenshot(path=str(PUB.parent / f"threshold-{width}.png"))
        if http:
            refs = page.locator("#links a").evaluate_all("nodes=>nodes.map(a=>a.href)")
            assert len(refs) == 6
            for ref in refs:
                with urlopen(ref, timeout=10) as res:
                    assert res.status == 200
        browser.close()
    if errors:
        raise RuntimeError(errors[:5])
    print(
        "Verified",
        path,
        len(output),
        "configurations, 12 profit bridges, 3 factor views, 5 viewport widths",
    )


if __name__ == "__main__":
    import sys

    check("--offline" not in sys.argv)
