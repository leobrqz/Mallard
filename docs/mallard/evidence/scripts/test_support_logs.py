import json, time, requests, urllib3, io, zipfile
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(n,c,e=''):
    results.append((n,bool(c),e)); print(('PASS ' if c else 'FAIL ')+n+((' :: '+str(e)) if e else ''), flush=True)
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
r=requests.get(base+'/api/v3/mallard/support-logs', verify=False); check('unauth support logs rejected 403', r.status_code==403, r.status_code)
r=v.get(base+'/api/v3/mallard/support-logs'); check('viewer support logs rejected 403', r.status_code==403, r.status_code)
r=s.get(base+'/api/v3/mallard/support-logs')
check('admin support logs returns zip download', r.status_code==200 and r.headers.get('content-type','').startswith('application/zip') and 'mallard-support-logs-' in r.headers.get('content-disposition','') and r.content[:2]==b'PK', (r.status_code, r.headers.get('content-disposition',''), len(r.content)))
check('support archive bounded size', len(r.content)<35*1024*1024+1024*1024, len(r.content))
zf=zipfile.ZipFile(io.BytesIO(r.content)); names=zf.namelist()
check('archive includes runtime summary and thread dump', 'crafty_sys_info.txt' in names and 'crafty_thread_dump.txt' in names, names[:12])
info=zf.read('crafty_sys_info.txt').decode('utf-8','replace')
check('summary includes real Crafty version, OS and privacy note', 'Crafty 4.11.1' in info and 'OS:' in info and 'secrets are excluded' in info, info[:160])
check('archive includes bounded Crafty and server log tails', any(n.startswith('logs/') and n.endswith('.log') for n in names) and any(n.startswith('server/Survival/') and n.endswith('.log') for n in names), [n for n in names if n.startswith('logs/') or n.startswith('server/')][:8])
raw_all=b''.join(zf.read(n) for n in names if not n.endswith('.zip'))
secrets=[creds['password'], 'live-test-token']
check('archive excludes credentials/tokens and config secret files', all(sec.encode() not in raw_all for sec in secrets) and not any('default-creds' in n or n.endswith('config.json') or n.endswith('tray.json') for n in names), [n for n in names if 'config' in n.lower()][:5])
# audit entry
audit=s.get(base+'/api/v2/crafty/logs/audit/').json().get('data',[])
check('support log download recorded in audit log', any('downloaded support logs' in str(e.get('log_msg','')) and 'via Mallard' in str(e.get('log_msg','')) for e in audit[:5]), audit[:1])

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True, accept_downloads=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=Support & diagnostics', timeout=8000); time.sleep(.5)
    stxt=page.locator('.page').inner_text()
    check('Settings shows Support & diagnostics superuser action', 'Support & diagnostics' in stxt and page.locator('button:has-text("Download support logs")').count()==1)
    page.screenshot(path='shots/190-settings-support-dark.png')
    with page.expect_download(timeout=15000) as dl_info:
        page.click('button:has-text("Download support logs")')
    dl=dl_info.value
    dest=dl.path()
    z2=zipfile.ZipFile(dest); n2=z2.namelist()
    check('UI download yields real zip archive with same structure', dl.suggested_filename.startswith('mallard-support-logs-') and dl.suggested_filename.endswith('.zip') and 'crafty_sys_info.txt' in n2 and any(x.startswith('server/Survival/') for x in n2), (dl.suggested_filename, len(n2)))
    page.wait_for_selector('.toast:has-text("Support archive built")', timeout=8000)
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Settings support section no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.set_viewport_size({'width':1440,'height':900})
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+'/mallard/settings', wait_until='networkidle'); vp.wait_for_selector('text=Support & diagnostics', timeout=8000); time.sleep(.4)
    vt=vp.locator('.page').inner_text()
    check('non-superuser sees support download restriction note (no button)', 'limited to superuser' in vt and vp.locator('button:has-text("Download support logs")').count()==0)
    check('no page errors in support logs test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
