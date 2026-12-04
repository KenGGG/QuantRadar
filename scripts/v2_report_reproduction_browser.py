"""Read-only actual-service acceptance for report list and step comparison."""
import argparse,json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'var/report-reproduction/browser'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--url',default='http://127.0.0.1:7242');args=parser.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport=dict(width=1440,height=1100));errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        response=page.request.get(args.url+'/api/v2/report-reproduction');assert response.status==200
        records=response.json()['items'];item=next(r for r in records if r['id']=='kronos-a-share-timing')
        detail=page.request.get(args.url+'/api/v2/report-reproduction/reports/'+item['id']).json()
        assert len(detail['steps'])==11 and detail['status'] in {'result_differs','repair_in_progress'}
        assert detail['audit_passed'] and isinstance(detail['actual_return'],(int,float)) and detail['reported_return']==.339
        assert all(not s.get('return_cause_confirmed',False) for s in detail['steps'])
        assert next(s for s in detail['steps'] if s['id']=='randomness')['cause_confirmed']
        page.goto(args.url,wait_until='domcontentloaded');page.get_by_role('menuitem',name='研报复现',exact=True).click()
        expect(page.get_by_role('heading',name='本地预测与回测',exact=True)).to_have_count(0)
        card=page.locator('.report-list-card').filter(has_text=item['title']);expect(card).to_be_visible()
        expect(card.get_by_text(f"{item['actual_return']*100:.2f}%",exact=True)).to_be_visible()
        search=page.get_by_role('searchbox',name='搜索复现研报');search.fill('not-a-report-9087');expect(page.get_by_text('没有匹配的复现研报',exact=True)).to_be_visible();search.fill('Kronos')
        page.screenshot(path=str(OUT/'desktop-list.png'),full_page=True)
        card.get_by_role('button',name='查看复现结果与逐步对照').click();expect(page.get_by_role('heading',name=item['title'],exact=True)).to_be_visible()
        assert 'report='+item['id'] in page.url
        left=page.get_by_role('article',name='确定研究对象与测试区间：原报告');right=page.get_by_role('article',name='确定研究对象与测试区间：本地执行')
        a=left.bounding_box();b=right.bounding_box();assert a and b and a['x']<b['x'] and abs(a['y']-b['y'])<2
        expect(page.get_by_role('article',name='微调Tokenizer并验证选模：本地执行').get_by_text('本地执行证据已核验',exact=True)).to_be_visible()
        page.get_by_label('筛选研究步骤').first.click();page.get_by_text('只看差异与未披露项',exact=True).last.click();expect(page.locator('#report-step-tokenizer')).to_have_count(0)
        page.get_by_label('筛选研究步骤').first.click();page.get_by_text('查看全部步骤',exact=True).last.click();expect(page.locator('#report-step-tokenizer')).to_have_count(1)
        page.get_by_text('查看每月48组候选评分与胜出理由',exact=True).click()
        assert len(detail['monthly_selection'])==9 and all(len(m['grid'])==48 for m in detail['monthly_selection'])
        page.get_by_label('选择月度参数验证').first.click();page.get_by_text('2025-09 测试月',exact=True).last.click()
        expect(page.get_by_text('胜出组合：',exact=False)).to_be_visible()
        page.locator('#report-step-data').evaluate("el=>el.scrollIntoView({block:'start'})")
        page.screenshot(path=str(OUT/'desktop-comparison.png'))
        page.go_back();expect(page.locator('.report-list-card').filter(has_text=item['title'])).to_be_visible()
        page.go_forward();expect(page.get_by_role('heading',name=item['title'],exact=True)).to_be_visible();page.reload();expect(page.get_by_role('heading',name=item['title'],exact=True)).to_be_visible()
        page.set_viewport_size(dict(width=390,height=844));page.wait_for_function('document.documentElement.scrollWidth<=window.innerWidth')
        mobile_left=page.get_by_role('article',name='确定研究对象与测试区间：原报告').bounding_box();mobile_right=page.get_by_role('article',name='确定研究对象与测试区间：本地执行').bounding_box()
        assert mobile_left and mobile_right and mobile_left['y']<mobile_right['y']
        page.locator('#report-step-data').evaluate("el=>el.scrollIntoView({block:'start'})")
        page.get_by_role('article',name='准备历史成分股与价量数据：本地执行').get_by_text('查看本步骤实际证据',exact=True).click()
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        page.screenshot(path=str(OUT/'mobile-comparison.png'))
        page.get_by_role('button',name='返回研报列表',exact=True).click();expect(page.locator('.report-list-card')).to_be_visible();assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        assert not errors,errors
        (OUT/'result.json').write_text(json.dumps(dict(passed=True,url=args.url,real_api=True,no_fixtures=True,no_mutations=True,reports=len(records),steps=11,monthly_candidates=432,list_before_detail=True,desktop_left_right=True,mobile_stacked=True,search=True,history_and_deep_link=True,uncertainty_separated_from_audit=True,page_errors=errors),indent=2),encoding='utf-8')
        browser.close();print('Real report catalog, comparison, history, monthly candidates and mobile acceptance passed.')


if __name__=='__main__':main()
