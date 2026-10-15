"""Headless UI acceptance against an isolated local API runtime."""
from pathlib import Path
import argparse,json
from playwright.sync_api import sync_playwright

OUT=Path('var/acceptance-data-reliability/ui-evidence');OUT.mkdir(parents=True,exist_ok=True)
parser=argparse.ArgumentParser();parser.add_argument('--url',default='http://127.0.0.1:7242/')
args=parser.parse_args()
with sync_playwright() as playwright:
    browser=playwright.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(args.url,wait_until='networkidle')
    page.get_by_text('数据与连接',exact=True).first.click()
    with page.expect_response(lambda r:'/api/v2/data/check' in r.url and r.request.method=='POST') as checked:
        page.get_by_role('button',name='手动检查',exact=True).click()
    report=checked.value.json()
    assert checked.value.ok and report['parser']['sdk_required'] is False
    page.get_by_text(report['expected_trade_date'] or '未验证',exact=False).first.wait_for(timeout=60000)
    page.get_by_text('510300.XSHG',exact=True).first.wait_for()
    # QMT may update independently; do not require yesterday's stale state.
    assert len(report['securities'])==4
    with page.expect_response(lambda r:'/api/v2/data/offline-preview' in r.url) as response:
        page.get_by_role('button',name='读取离线文件',exact=True).click()
    preview=response.value.json()
    assert response.value.ok and preview['parser']['sdk_required'] is False
    assert preview['parser']['parser']=='sunnysab/qmt-parser' and preview['count']>0
    page.get_by_text('未复权原始数据',exact=True).wait_for()
    page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'), 'Mobile overflow'
    assert not errors,errors
    (OUT/'result.json').write_text(json.dumps({'passed':True,'url':args.url,'page_errors':errors}),encoding='utf-8')
    browser.close()
