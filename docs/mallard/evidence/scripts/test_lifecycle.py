import json, time, os, subprocess, sys, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'
TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'
creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt'))
SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(name, cond, extra=''):
    results.append((name, bool(cond), extra))
    print(('PASS ' if cond else 'FAIL ')+name+((' :: '+str(extra)) if extra else ''), flush=True)
def wait(cond, timeout=30, step=0.25):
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
    page=ctx.new_page()
    errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle')
    page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]')
    page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(1.5)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(0.4)
    check('server initially online', page.locator('.head-actions button:has-text("Stop")').count()==1)

    # stop via UI with confirmation
    page.click('.head-actions button:has-text("Stop")'); page.wait_for_selector('.dialog'); time.sleep(0.35)
    dlg=page.locator('.dialog').inner_text()
    check('stop confirmation names target and affected players', 'Stop Survival?' in dlg and 'Target' in dlg and 'player' in dlg, dlg.replace('\n',' | ')[:180])
    page.screenshot(path='shots/30-confirm-stop-dark.png')
    page.click('.dialog button:has-text("Stop server")')
    page.wait_for_selector('.head-actions button:has-text("Start server")', timeout=20000)
    page.wait_for_selector('.alert-row:has-text("Server is offline")', timeout=8000)
    time.sleep(0.6)
    check('stop action updates overview to offline', page.locator('.pill:has-text("Offline")').count()>0 and page.locator('text=Unavailable offline').count()>0)
    check('offline overview shows honest empty players state', page.locator('text=The server is offline. Player names and samples will appear').count()==1)
    page.screenshot(path='shots/31-overview-offline-dark.png')

    # console offline
    page.click('button.nav-item:has-text("Console")'); page.wait_for_url('**/console**'); time.sleep(1.5)
    page.wait_for_selector('.console-page', timeout=8000)
    check('offline console shows offline banner', page.locator('.readonly-banner.warn:has-text("Server is offline")').count()==1)
    check('offline console disables Send button', page.locator('button.send-btn').is_disabled())
    inp=page.locator('input.cmd-input'); inp.click(); inp.type('list'); time.sleep(0.2); page.keyboard.press('Control+Enter'); time.sleep(0.5)
    check('offline Ctrl+Enter does not send and shows hint', page.locator('.hint-line.error:has-text("offline")').count()==1 and inp.input_value()=='list')
    page.screenshot(path='shots/32-console-offline-dark.png')
    s=requests.Session(); s.verify=False
    s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', json={'command':'list'})
    check('backend rejects execute with 409 while offline', r.status_code==409 and r.json().get('error')=='SERVER_OFFLINE', (r.status_code, r.text[:80]))
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/actions/clone_server', json={})
    check('backend rejects clone_server action while not whitelisted', r.status_code==404)

    # restart the whole Crafty backend while console is open -> reconnect
    ps="Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*main.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
    subprocess.run(['powershell','-NoProfile','-Command',ps], capture_output=True)
    page.wait_for_selector('.stream-banner.warn', timeout=12000)
    check('backend restart drops stream and shows reconnecting UI', 'Reconnecting' in page.locator('.stream-banner').inner_text(), page.locator('.stream-banner').inner_text())
    time.sleep(2)
    logf=open(TMP+r'\crafty-mallard.log','w',encoding='utf-8')
    proc=subprocess.Popen([TMP+r'\venv\Scripts\python.exe','main.py','-d'], cwd=TMP+r'\crafty', stdout=logf, stderr=subprocess.STDOUT, creationflags=0x00000008|0x00000200)
    def backend_up():
        try:
            return requests.get(base+'/api/v3/mallard/me', verify=False, timeout=2).status_code==403
        except Exception: return False
    check('restarted Crafty backend accepts connections', wait(backend_up, 25))
    check('open console reconnects after backend restart', wait(lambda: page.locator('.stream-pill:has-text("Live")').count()==1, 25))
    time.sleep(1.5)
    # start server via UI from overview
    page.click('.sidebar button.nav-item:has-text("Overview")'); page.wait_for_url('**/overview**'); page.wait_for_selector('.head-actions button:has-text("Start server")', timeout=10000)
    page.click('.head-actions button:has-text("Start server")')
    check('UI Start server brings server online', wait(lambda: page.locator('.head-actions button:has-text("Stop")').count()==1, 35000))
    page.wait_for_selector('.player-name', timeout=5000) if page.locator('.player-name').count() else None
    time.sleep(1)
    page.screenshot(path='shots/33-overview-online-after-restart-dark.png')
    # console receives live logs again after backend restart + start
    page.click('button.nav-item:has-text("Console")'); page.wait_for_url('**/console**'); page.wait_for_selector('.stream-pill:has-text("Live")', timeout=15000)
    page.wait_for_selector('.log-row', timeout=15000); time.sleep(1)
    token=str(int(time.time()))
    inp=page.locator('input.cmd-input'); inp.click(); inp.type(f'say lifecycle-{token}', delay=10); time.sleep(0.2); page.keyboard.press('Control+Enter')
    page.wait_for_selector(f'.log-row:has-text("lifecycle-{token}")', timeout=12000)
    check('console live logs and commands work after full backend restart', True)
    page.screenshot(path='shots/34-console-online-after-restart-dark.png')
    check('no page errors during lifecycle test', len(errs)==0, errs[:3])
    browser.close()

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
