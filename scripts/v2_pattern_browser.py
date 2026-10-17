"""Real desktop/mobile browser acceptance against the deployed application."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/research-v2/browser'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport=dict(width=1536,height=1024))
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:7242/',wait_until='domcontentloaded',timeout=60000)
        page.get_by_role('menuitem',name='自动研究',exact=True).click()
        page.get_by_role('heading',name='基于K线形态的自动研究').wait_for()
        page.locator('.pr-candles').wait_for()
        page.locator('.pr-metrics').get_by_text('—',exact=True).wait_for(state='detached')
        page.screenshot(path=str(OUT/'desktop.png'))
        assert page.locator('.pr-shell').evaluate('(e)=>e.scrollWidth<=window.innerWidth')
        for tab in ['相似形态','特征分析','模型表现','策略回测','候选股票','研究报告']:
            page.locator('.pr-results .pr-tabs').get_by_role('button',name=tab,exact=True).click()
        assert page.get_by_role('link',name='下载完整研究包（模型、策略、原始回测）').count()==1
        page.locator('.pr-results .pr-tabs').get_by_role('button',name='研究结果',exact=True).click()
        page.set_viewport_size(dict(width=390,height=844))
        page.screenshot(path=str(OUT/'mobile.png'))
        assert page.locator('.pr-shell').evaluate('(e)=>e.scrollWidth<=window.innerWidth')
        page.set_viewport_size(dict(width=1536,height=1024))
        page.get_by_role('button',name='新建研究',exact=True).click()
        page.locator('.pr-candles').wait_for()
        start=page.get_by_label('区间开始').input_value()
        box=page.locator('.pr-candles').bounding_box()
        page.mouse.move(box['x']+box['width']*.3,box['y']+70)
        page.mouse.down();page.mouse.move(box['x']+box['width']*.55,box['y']+80,steps=6);page.mouse.up()
        assert page.get_by_label('区间开始').input_value()!=start
        assert not errors,errors
        (OUT/'RESULTS.json').write_text(json.dumps(dict(desktop=True,mobile=True,no_horizontal_overflow=True,
            tabs=True,real_local_preview=True,kline_drag_selection=True,page_errors=errors),indent=2),encoding='utf-8')
        browser.close()
    print('PASS desktop/mobile, all result tabs, real preview and Kline selection')


if __name__=='__main__':main()
