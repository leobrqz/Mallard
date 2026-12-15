import json, time, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(n,c,e=''):
    results.append((n,bool(c),e)); print(('PASS ' if c else 'FAIL ')+n+((' :: '+str(e)) if e else ''), flush=True)
def wait(cond, timeout=15, step=0.25):
    t0=time.time()
    while time.time()-t0<timeout:
        try:
            if cond(): return True
        except Exception: pass
        time.sleep(step)
    return False
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
pid=s.get(base+f'/api/v3/mallard/servers/{SID}/backups').json()['data']['policies'][0]['id']
r=v.patch(base+f'/api/v2/servers/{SID}/backups/backup/{pid}/', json={'max_backups':9}); check('viewer backup policy PATCH rejected 403', r.status_code==403, r.status_code)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/backups', wait_until='networkidle'); page.wait_for_selector('.policy', timeout=8000); time.sleep(.6)
    page.click('button:has-text("Edit policy")'); page.wait_for_selector('.modal'); time.sleep(.3)
    check('Edit policy modal loads real policy name and limits', page.locator('.modal input[type=text]').first.input_value()=='Default Backup' and page.locator('.modal input[type=number]').input_value()=='0', page.locator('.modal').inner_text()[:120])
    page.locator('.modal input[type=number]').fill('3')
    page.fill('.modal input[placeholder="say Backup starting"]', 'say policy-before')
    page.screenshot(path='shots/103-backup-policy-dark.png')
    page.click('.modal button:has-text("Save policy")'); page.wait_for_selector('.toast:has-text("Backup policy updated")', timeout=6000); time.sleep(.5)
    raw=s.get(base+f'/api/v2/servers/{SID}/backups/').json()
    pol=raw[pid]
    check('Backup policy save persists max_backups and before command', pol['max_backups']==3 and pol['before']=='say policy-before', {k:pol.get(k) for k in ['max_backups','before','backup_name']})
    # restore original values
    page.click('button:has-text("Edit policy")'); page.wait_for_selector('.modal'); time.sleep(.3)
    page.locator('.modal input[type=number]').fill('0'); page.fill('.modal input[placeholder="say Backup starting"]', '')
    page.click('.modal button:has-text("Save policy")'); page.wait_for_selector('.toast:has-text("Backup policy updated")', timeout=6000); time.sleep(.5)
    pol=s.get(base+f'/api/v2/servers/{SID}/backups/').json()[pid]
    check('Backup policy restored original values', pol['max_backups']==0 and pol['before']=='', {k:pol.get(k) for k in ['max_backups','before']})
    check('no page errors in backup policy test', len(errs)==0, errs[:3])
    c.close(); b.close()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
