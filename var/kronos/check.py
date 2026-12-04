import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
out=Path('var/kronos');out.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000})
    # This column is independent of metadata API availability.
    page.route('**/api/v2/strategies',lambda route:route.fulfill(json=[]))
    page.route('**/api/v2/runs',lambda route:route.fulfill(json=[]))
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto('http://127.0.0.1:5176/v2.html')
    page.get_by_role('menuitem',name='研报复现',exact=True).click()
    expect(page.get_by_role('heading',name='研报复现',exact=True)).to_be_visible()
    expect(page.get_by_text('专栏已收录，尚未运行本地复现',exact=True)).to_be_visible()
    page.get_by_placeholder('搜索研报、模型或研究标的').fill('no-match')
    expect(page.get_by_text('没有匹配的复现专题')).to_be_visible()
    page.get_by_placeholder('搜索研报、模型或研究标的').fill('kronos')
    with page.expect_download() as info:
        page.get_by_role('button',name='导出复现协议 JSON').click()
    info.value.save_as(str(out/'protocol.json'))
    protocol=json.loads((out/'protocol.json').read_text(encoding='utf-8'))
    assert protocol['executed'] is False and protocol['local_results'] is None
    page.get_by_role('tab',name='复现流程',exact=True).click()
    expect(page.get_by_text('未执行',exact=True)).to_have_count(6)
    page.get_by_role('tab',name='结果与差异',exact=True).click()
    expect(page.get_by_text('暂无本地复现结果')).to_be_visible()
    page.screenshot(path=str(out/'desktop.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.get_by_role('tab',name='方法与范围',exact=True).click()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.screenshot(path=str(out/'mobile.png'),full_page=True)
    assert not errors,errors
    (out/'browser.json').write_text(json.dumps({'passed':True,'api':'empty metadata fixtures; no API mutations','desktop':True,'mobile_no_overflow':True,'search':True,'tabs':True,'export':True,'page_errors':errors},indent=2),encoding='utf-8')
    browser.close()
print('Kronos column desktop/mobile, search, tabs and protocol export passed.')

