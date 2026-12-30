"""Check local or installed HTML, input controls, report data and package hashes."""

from hashlib import sha256
from urllib.parse import urlparse
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from . import BOOKS, PERIODS, RESULTS, RISK, read
from .dossier import FILES, PUB, URL, digest

VERIFY = """() => {
const set=(id,v)=>{const el=document.getElementById(id);el.value=v;el.dispatchEvent(new Event("change"))};
const all=[],options=id=>Array.from(document.getElementById(id).options,x=>x.value);
for (const sample of options("sample")){
 set("sample",sample);
 for(const book of options("book")){
   set("book",book);
   for (const k of options("policy")){
    set("policy",k);
    const s=Array.from(document.querySelectorAll("#kpis strong"),n=>n.textContent);
    if(s.length!==4||document.querySelectorAll("#curve polyline").length!==2)throw Error("Missing graph");
    const selected=document.querySelector("#matrix tr.active button").dataset.k;
    if(selected!==k||document.querySelector("#curve").innerHTML.includes("NaN"))throw Error("Selection mismatch");
    all.push([sample,book,k,...s]);
   }
 }
}
const extra=[];
for (const g of options("sg")){
 set("sg",g);set("ig",g);set("tg",g);
 for(const c of options("n"))for(const z of options("part")){
  set("n",c);set("part",z);
  if(document.querySelectorAll("#streak tbody tr").length!==7)throw Error("Streak table");
 }
 for(const b of options("tb")){
  set("tb",b);
  if(document.querySelectorAll("#threshold tbody tr").length!==17)throw Error("Threshold table");
 }
 for(const k of options("ik")){
  set("ik",k);
  const trs=document.querySelectorAll("#timingTable tbody tr");
  if(trs.length!==6)throw Error("Timing rows missing");
  extra.push([g,k,trs[2].cells[1].textContent,trs[2].cells[2].textContent]);
 }
}
for(const g of options("cg")){
 set("cg",g);
 for(const v of options("cv")){
   set("cv",v);
   const mode=document.getElementById("cp");
   if(mode.disabled!==(v==="cfo_pos"))throw Error("Incompatible timing");
   for (const p of (v==="base"?options("cp"):["close"])){
    set("cp",p);
    if(document.querySelectorAll("#combined tbody tr").length!==(p==="low"?6:8))throw Error("Combination rows");
   }
 }
}
return [all,extra];
}"""


def screen(page):
    page.locator("#policy").select_option("half12")
    page.locator("#curve").focus()
    page.keyboard.press("ArrowRight")
    assert "2019-01" in page.locator("#hover").inner_text()
    page.locator('#matrix button[data-k="down3"]').click()
    assert "10.81%" in page.locator("#kpis").inner_text()
    page.locator('#quick button[data-key="half12"]').click()
    assert "27.23%" in page.locator("#kpis").inner_text()
    assert page.locator("#events tbody tr").count() == 33
    page.locator("#sells summary").click()
    assert page.locator("#events").is_visible()
    page.locator("#price").fill("9.0")
    assert "未达到" in page.locator("#answer").inner_text()
    page.locator("#qty").fill("2000")
    page.locator("#payout").fill("200")
    page.locator("#price").fill("4.30")
    assert "4.3000" in page.locator("#answer").inner_text()
    assert "已达到" in page.locator("#answer").inner_text()
    page.locator("#qty").fill("0")
    assert "有效" in page.locator("#answer").inner_text()
    page.locator("#reset").click()
    assert "−15.27%" in page.locator("#answer").inner_text()
    assert "−4.16%" in page.locator("#riskanswer").inner_text()
    page.locator("#bounce").click()
    assert "1.12%" in page.locator("#riskanswer").inner_text()
    page.locator("#weight").fill("101")
    assert "请输入" in page.locator("#riskanswer").inner_text()


def pct(x):
    return f"{x:.2f}%".replace("-", "−")


def check(http):
    path = URL + "report.html" if http else (PUB / "report.html").as_uri()
    if http:
        for item in FILES:
            with urlopen(URL + item, timeout=30) as resp:
                assert resp.status == 200 and digest(PUB / item) == sha256(resp.read()).hexdigest(), item
    errors = []
    with sync_playwright() as w:
        browser = w.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1320, "height": 920})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda x: errors.append(x.url)
            if urlparse(x.url).scheme != "file" and not x.url.startswith(URL)
            else None,
        )
        page.goto(path)
        assert page.locator("#zip").is_visible() == http
        all_rows, more = page.evaluate(VERIFY)
        truth = {k: read(RESULTS / (k + ".json")) for k in PERIODS}
        for group, result in truth.items():
            result["strict"]["lowhalf12"] = read(RESULTS / (group + "_touch_summary.json"))
        n = sum(len(d[b]) for d in truth.values() for b in BOOKS)
        assert len(all_rows) == len({tuple(row[:3]) for row in all_rows}) == n
        for group, book, key, *shown in all_rows:
            q = truth[group][book][key]["stats"]
            expected = [pct(q["cagr"]), pct(abs(q["dd"])), pct(q["invested"]), str(q["deep20"]) + " 天"]
            if expected != shown:
                raise ValueError((group, book, key, expected, shown))
        raw = read(RESULTS / "timing.json")
        for group, key, cagr, dd in more:
            q = next(r for r in raw if r["group"] == group and r["key"] == key and r["mode"] == "low_next")
            assert [cagr, dd] == [pct(q["cagr"]), pct(-q["dd"])]
        page.reload()
        screen(page)
        for width in (1320, 980, 768, 390, 320):
            page.set_viewport_size({"width": width, "height": 940})
            page.goto(path)
            page.wait_for_timeout(120)
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            assert not page.evaluate(
                "/NaN|undefined|Infinity/.test(document.querySelector('main').innerText)"
            )
            if not http:
                page.screenshot(path=str(RISK / f"report-{width}.png"))
                if width == 390:
                    page.locator("#timing").screenshot(path=str(RISK / "timing-390.png"))
        browser.close()
    if errors:
        raise ValueError(errors)
    print("validated", path, len(all_rows), len(more), flush=True)


if __name__ == "__main__":
    check(False)
    check(True)
