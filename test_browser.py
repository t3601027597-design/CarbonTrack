# Local Chromium test; run with app.py listening on port 8765.
from playwright.sync_api import sync_playwright, expect
import time, json
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox']); c=b.new_context(accept_downloads=True); page=c.new_page(); errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept());page.goto('http://127.0.0.1:8765');
    def nav(n):page.get_by_role('button',name=n,exact=True).click()
    def sync():expect(page.locator('#accountStatus')).to_contain_text('已儲存至雲端',timeout=10000)
    def auth(email,register=True):
        page.locator('#email').fill(email);page.locator('#password').fill('test-password-123');nav('註冊' if register else '登入');expect(page.locator('#accountStatus')).to_contain_text('已登入')
    def logout():nav('登出');expect(page.locator('#authForm')).to_be_visible()
    nav('盤查紀錄');nav('載入示範資料（取代目前紀錄）');nav('總覽');expect(page.locator('#metrics')).to_contain_text('13.040');print('PASS guest demo and scope totals')
    email=f'a{time.time_ns()}@example.com';auth(email);nav('企業資料');page.locator('#org').fill('測試 A');nav('儲存企業資料');sync();nav('新增盤查');page.locator('#scope').select_option('2');page.locator('#source').fill('測試電力');page.locator('#amount').fill('1000');page.locator('#factor').fill('0.5');page.locator('#reference').fill('測試係數');expect(page.locator('#preview')).to_contain_text('0.500');nav('儲存紀錄');sync();expect(page.locator('#rows')).to_contain_text('0.500');nav('編輯');page.locator('#amount').fill('2000');nav('更新紀錄');sync();expect(page.locator('#rows')).to_contain_text('1.000');page.locator('#filter').select_option('1');expect(page.locator('#rows')).not_to_contain_text('測試電力');page.locator('#filter').select_option('all');page.locator('#search').fill('不存在');expect(page.locator('#rows')).not_to_contain_text('測試電力');page.locator('#search').fill('');
    with page.expect_download() as d:nav('匯出 CSV')
    assert '測試電力' in open(d.value.path(),encoding='utf-8-sig').read();nav('報告匯出');
    with page.expect_download() as d:nav('匯出 JSON 備份')
    data=json.load(open(d.value.path()));assert data['records'][0]['amount']==2000;page.pdf(path='/tmp/ct-test.pdf');page.reload();expect(page.locator('#accountStatus')).to_contain_text('已登入');expect(page.locator('#metrics')).to_contain_text('1.000');print('PASS registration, company, add/edit/filter/search, CSV, JSON, print rendering, reload persistence')
    logout();auth(f'b{time.time_ns()}@example.com');expect(page.locator('#metrics')).to_contain_text('0.000');expect(page.locator('#context')).not_to_contain_text('測試 A');logout();auth(email,False);expect(page.locator('#metrics')).to_contain_text('1.000');nav('盤查紀錄');nav('刪除');sync();expect(page.locator('#rows')).not_to_contain_text('測試電力');nav('報告匯出');page.locator('#restore').set_input_files({'name':'backup.json','mimeType':'application/json','buffer':json.dumps(data).encode()});sync();expect(page.locator('#reportBody')).to_contain_text('1.000');nav('盤查紀錄');nav('清除全部紀錄');sync();nav('排放係數');expect(page.locator('#factorRows')).to_contain_text('外購電力');print('PASS logout, second account isolation, login, delete, restore, clear, factors');assert not errors,errors;b.close()
