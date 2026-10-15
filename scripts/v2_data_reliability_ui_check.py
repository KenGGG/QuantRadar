"""Headless UI acceptance against an isolated local API runtime."""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright

OUT=Path('var/acceptance-data-reliability/ui-evidence');OUT.mkdir(parents=True,exist_ok=True)
with sync_playwright() as playwright:
    browser=playwright.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('http://127.0.0.1:5174/',wait_until='networkidle')
    page.get_by_text('数据与连接',exact=True).first.click()
    page.get_by_role('button',name='手动检查',exact=True).click()
    page.get_by_text('2026-10-14',exact=False).first.wait_for(timeout=60000)
    page.get_by_text('510300.XSHG',exact=True).first.wait_for()
    assert page.get_by_text('更新滞后',exact=True).count()>=1
    page.get_by_role('button',name='读取离线文件',exact=True).click()
    page.get_by_text('sdk_required',exact=False).first.wait_for(timeout=10000)
    assert 'sunnysab/qmt-parser' in page.locator('body').inner_text()
    page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'), 'Mobile overflow'
    assert not errors,errors
    (OUT/'result.json').write_text(json.dumps({'passed':True,'page_errors':errors}),encoding='utf-8')
    browser.close()
