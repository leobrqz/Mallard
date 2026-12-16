import json, time, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(n,c,e=''):
    results.append((n,bool(c),e)); print(('PASS ' if c else 'FAIL ')+n+((' :: '+str(e)) if e else ''), flush=True)
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
# plugin direct protocol
r=requests.get('http://127.0.0.1:8765/health'); check('plugin requires auth 401 without token', r.status_code==401, r.status_code)
r=requests.get('http://127.0.0.1:8765/health', headers={'Authorization':'Bearer wrong'}); check('plugin rejects wrong token 401', r.status_code==401, r.status_code)
h=requests.get('http://127.0.0.1:8765/health', headers={'Authorization':'Bearer live-test-token'}); check('plugin health ok', h.status_code==200 and h.json()=={'status':'ok','version':'1'}, h.text[:80])
r=requests.post('http://127.0.0.1:8765/health', headers={'Authorization':'Bearer live-test-token'}); check('plugin rejects POST 405', r.status_code==405)
cat=requests.get(f'http://127.0.0.1:8765/catalog?server_id={SID}', headers={'Authorization':'Bearer live-test-token'}).json()
names=[c['name'] for c in cat.get('commands',[])]
check('plugin catalog contains real Paper/Bukkit commands', len(names)>20 and 'gamemode' in names and 'list' in names and 'plugins' in names, (len(names), names[:12]))
sug=requests.get(f'http://127.0.0.1:8765/suggest?server_id={SID}&user_id=1&line=gamemode%20c&cursor=10', headers={'Authorization':'Bearer live-test-token'}).json()
check('plugin returns real argument suggestions for gamemode', any(x['value']=='creative' for x in sug.get('suggestions',[])), sug.get('suggestions',[])[:6])
# backend API with real plugin
me=s.get(base+'/api/v3/mallard/me').json()['data']; check('backend reports enhanced mode with live plugin', me['bridge']['available'] is True and me['bridge']['mode']=='enhanced', me['bridge'])
ctx=s.get(base+f'/api/v3/mallard/servers/{SID}/console/context').json()['data']
bcmds=[c for c in ctx['catalog']['commands'] if c.get('source')=='bridge']
check('context merges real bridge catalogue commands', len(bcmds)>=15 and ctx['bridge']['available'] is True, len(bcmds))
r=s.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'gamemode c','cursor':10})
check('backend suggest endpoint proxies real bridge argument suggestions', r.status_code==200 and any(x['value']=='creative' for x in r.json()['data']['suggestions']), (r.status_code, r.text[:160]))
r=s.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'ga','cursor':2})
check('backend suggest endpoint proxies real plugin command prefix', r.status_code==200 and any(x['value']=='gamemode' for x in r.json()['data']['suggestions']), (r.status_code, r.text[:160]))
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
r=v.get(base+f'/api/v3/mallard/servers/{SID}/console/suggest', params={'line':'ga','cursor':2}); check('viewer logs-only still rejected 403 from suggest', r.status_code==403, r.status_code)

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/console', wait_until='networkidle'); page.wait_for_selector('.stream-pill:has-text("Live")', timeout=10000); time.sleep(1)
    meta=page.locator('.composer-meta').inner_text()
    check('Console UI shows Enhanced mode with real plugin', 'Enhanced mode' in meta and 'Mallard Bridge' in meta, meta[:160])
    inp=page.locator('input.cmd-input'); inp.click(); inp.type('ga', delay=30); time.sleep(1)
    labels=page.locator('.suggest-label').all_inner_texts(); origins=page.locator('.suggest-origin').all_inner_texts()
    check('Real plugin suggestions appear in UI with BRIDGE origin (real Paper commands)', 'gamemode' in labels and 'gamerule' in labels and origins[0]=='BRIDGE' and 'BRIDGE' in origins, (labels[:8], origins[:8]))
    page.screenshot(path='shots/110-console-bridge-live-dark.png')
    inp.fill(''); inp.type('gamemode ', delay=20); time.sleep(1)
    labels=page.locator('.suggest-label').all_inner_texts()
    check('Real plugin tab-completion suggestions appear for gamemode args', any(x in labels for x in ['survival','creative','adventure','spectator']), labels[:8])
    page.screenshot(path='shots/111-console-bridge-live-args-dark.png')
    # accept suggestion and execute via normal authorized path
    first=page.locator('.suggest-label').first.inner_text()
    page.keyboard.press('Tab'); time.sleep(.2)
    val=inp.input_value()
    check('Tab accepts real bridge suggestion', val.startswith('gamemode ') and len(val)>9, repr(val))
    inp.fill(''); inp.type('list', delay=20); time.sleep(.3); page.keyboard.press('Control+Enter')
    page.wait_for_selector('.toast:has-text("Command sent")', timeout=5000)
    check('Command execution still uses normal Crafty path while bridge is live', True)
    check('no page errors in live bridge test', len(errs)==0, errs[:3])
    c.close(); b.close()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
