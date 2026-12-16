import json, time, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'
creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(name, cond, extra=''):
    results.append((name, bool(cond), extra)); print(('PASS ' if cond else 'FAIL ')+name+((' :: '+str(extra)) if extra else ''), flush=True)
def wait(cond, timeout=15, step=0.25):
    t0=time.time()
    while time.time()-t0<timeout:
        try:
            if cond(): return True
        except Exception: pass
        time.sleep(step)
    return False

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    ctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True)
    page=ctx.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/console', wait_until='networkidle'); page.wait_for_selector('.stream-pill:has-text("Live")', timeout=10000); time.sleep(1)
    badge=page.locator('.source-badge').first.inner_text()
    check('Console shows Enhanced mode when bridge is connected', 'Enhanced mode' in badge and 'Mallard Bridge' in badge, badge)
    check('Console shows bridge command count in index label', page.locator('.index-badge').inner_text().find('Paper 1.21.4')>=0)
    inp=page.locator('input.cmd-input'); inp.click(); inp.type('plug', delay=30); time.sleep(1.2)
    labels=page.locator('.suggest-label').all_inner_texts(); origins=page.locator('.suggest-origin').all_inner_texts()
    check('Bridge supplies plugin command suggestions with bridge origin', labels[:2]==['pluginfo','pluginreload'] and origins[:2]==['BRIDGE','BRIDGE'], (labels, origins))
    page.screenshot(path='shots/50-console-bridge-plugin-dark.png')
    inp.fill(''); inp.type('bridgecmd ', delay=20); time.sleep(1.1)
    labels=page.locator('.suggest-label').all_inner_texts()
    check('Bridge supplies contextual plugin arguments before local fallbacks', labels[:2]==['Steve','Alex'], labels)
    page.screenshot(path='shots/51-console-bridge-args-dark.png')
    page.keyboard.press('Tab'); time.sleep(.2)
    check('Tab accepts bridge suggestion', inp.input_value().startswith('bridgecmd Steve'), repr(inp.input_value()))
    # timeout -> local still works
    inp.fill(''); inp.type('slowword', delay=10); time.sleep(1.2)
    badge_texts=page.locator('.composer-meta').inner_text()
    check('Bridge timeout is nonblocking and visibly falls back to local index', 'Bridge timeout' in badge_texts and 'local index still active' in badge_texts, badge_texts)
    inp.fill(''); inp.type('ga', delay=20); time.sleep(.5)
    labels=page.locator('.suggest-label').all_inner_texts(); origins=page.locator('.suggest-origin').all_inner_texts()
    check('Local suggestions remain available after bridge timeout', 'gamemode' in labels and 'VANILLA' in origins, (labels, origins))
    check('no page errors in bridge test', len(errs)==0, errs[:3])
    ctx.close(); browser.close()

# API permission checks for suggest endpoint
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
r=s.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'bridgecmd ','cursor':10})
check('Backend suggest endpoint returns bridge suggestions', r.status_code==200 and any(x['value']=='Steve' for x in r.json()['data']['suggestions']), (r.status_code, r.text[:120]))
r=s.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'slowword','cursor':8})
check('Backend suggest endpoint returns 504 on bridge timeout', r.status_code==504 and r.json().get('error')=='BRIDGE_TIMEOUT', (r.status_code, r.text[:100]))
r=s.get(base+f'/api/v3/mallard/servers/{SID}/console/context')
d=r.json()['data']
check('Context includes bridge catalog command', any(c['name']=='bridgecmd' and c['source']=='bridge' for c in d['catalog']['commands']) and d['bridge']['available'] is True)
for user,pw,label in [('viewer','ViewerPass!123','viewer'),('operator','OperatorPass!123','operator')]:
    rs=requests.Session(); rs.verify=False; rs.post(base+'/api/v2/auth/login/', json={'username':user,'password':pw})
    r=rs.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'bridgecmd ','cursor':10})
    if label=='viewer':
        check('viewer (Logs only) rejected from bridge suggest 403', r.status_code==403, r.status_code)
    else:
        check('operator (Terminal+Commands) allowed bridge suggest 200', r.status_code==200, (r.status_code, r.text[:80]))
rs=requests.Session(); rs.verify=False
r=rs.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'bridgecmd ','cursor':10})
check('unauthenticated bridge suggest rejected 403', r.status_code==403, r.status_code)

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
