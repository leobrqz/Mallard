import json, time, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt'))
results=[]
def check(n,c,e=''):
    results.append((n,bool(c),e)); print(('PASS ' if c else 'FAIL ')+n+((' :: '+str(e)) if e else ''), flush=True)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=OpenMetrics'); time.sleep(.5)
    page.click('button.admin-row:has-text("Audit log")'); page.wait_for_url('**/settings/audit'); page.wait_for_selector('.audit-table tbody tr', timeout=8000); time.sleep(.7)
    rows=page.locator('.audit-table tbody tr').count(); txt=page.locator('.page').inner_text()
    check('Audit page lists real Crafty audit entries', rows>0 and 'logged in' in txt, rows)
    check('Audit table includes actor, target, action and source IP', page.locator('.audit-table thead th').all_inner_texts()==['TIME','ACTOR','TARGET','ACTION','SOURCE IP'] and '127.0.0.1' in txt)
    page.screenshot(path='shots/105-audit-dark.png')
    page.fill('.search-box input', 'via Mallard'); time.sleep(.5)
    rows2=page.locator('.audit-table tbody tr').count(); txt2=page.locator('.table-wrap').inner_text()
    check('Audit search finds Mallard actions (files/backups/access/webhooks)', rows2>0 and 'via Mallard' in txt2 and 'admin' in txt2, rows2)
    # filter panel target
    page.fill('.search-box input', ''); time.sleep(.3)
    page.locator('.toolbar select').first.select_option('panel'); time.sleep(.4)
    tgts=page.locator('.audit-table .target').all_inner_texts()
    check('Target filter panel excludes server entries', len(tgts)>0 and all(t=='Panel' for t in tgts), set(tgts))
    page.locator('.toolbar select').first.select_option('all'); time.sleep(.3)
    page.locator('.toolbar select').nth(1).select_option('viewer'); time.sleep(.4)
    actors=set(page.locator('.audit-table .actor').all_inner_texts())
    check('Actor filter narrows to selected actor', actors=={'viewer'}, actors)
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Audit no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/106-mobile-audit-dark.png')
    vctx=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vctx.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+'/mallard/settings/audit', wait_until='networkidle'); vp.wait_for_selector('text=Superuser access required', timeout=8000)
    check('Non-superuser sees denied state on Audit page', vp.locator('h2:has-text("Superuser access required")').count()==1)
    check('no page errors in audit test', len(errs)==0, errs[:3])
    vctx.close(); c.close(); b.close()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
