import json, time, os, base64, requests, urllib3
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

s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
# API: traversal and permission checks
r=s.get(base+f'/api/v3/mallard/servers/{SID}/files', params={'path':'../'})
check('files traversal rejected 400', r.status_code==400 and r.json().get('error')=='INVALID_PATH', (r.status_code, r.text[:80]))
r=s.get(base+f'/api/v3/mallard/servers/{SID}/files/content', params={'path':'server.jar'})
check('binary jar content rejected 415/413', r.status_code in (413,415), (r.status_code, r.text[:80]))
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
for path in ['files','host','integrations']:
    r=v.get(base+f'/api/v3/mallard/servers/{SID}/{path}')
    if path=='files':
        check('viewer files rejected 403', r.status_code==403, r.status_code)
    elif path=='host':
        check('viewer host allowed with server membership 200', r.status_code==200, r.status_code)
    else:
        check('viewer integrations allowed read-only 200', r.status_code==200, r.status_code)
r=v.post(base+f'/api/v3/mallard/servers/{SID}/files/create', json={'parent':'','name':'nope.txt','directory':False})
check('viewer file create rejected 403', r.status_code==403, r.status_code)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    ctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=ctx.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(1)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)

    # ---- Host page
    page.click('button.nav-item:has-text("Host")'); page.wait_for_url('**/host**'); page.wait_for_selector('.spark', timeout=8000); time.sleep(1)
    body=page.locator('.page').inner_text()
    check('Host page shows machine host metrics and Java process section', 'Host CPU' in body and 'Host memory' in body and 'Server drive free' in body and 'Java process' in body and 'Host uptime' in body)
    check('Host page builds live CPU sparkline samples', page.locator('.spark path.line.host').count()==1 and page.locator('.spark path.line.proc').count()==1)
    check('Host page distinguishes Java process from host', 'Share of host RAM' in body and 'PID' in body)
    page.screenshot(path='shots/70-host-dark.png')
    # host endpoint real fields
    hd=s.get(base+f'/api/v3/mallard/servers/{SID}/host').json()['data']; check('Host endpoint returns real psutil counters', hd['host']['mem_total'] and hd['host']['disk_free'] and hd['host']['uptime_seconds']>0, {k:hd['host'][k] for k in ['mem_percent','disk_free','uptime_seconds']})

    # ---- Files page
    page.click('button.nav-item:has-text("Files")'); page.wait_for_url('**/files**'); page.wait_for_selector('.entry-row', timeout=8000); time.sleep(.8)
    names=page.locator('.entry-name').all_inner_texts()
    check('Files page lists real server directory', 'server.jar' in names or 'server.properties' in names, names[:10])
    page.screenshot(path='shots/71-files-dark.png')
    # open server.properties
    page.locator('.entry-row:has-text("server.properties")').click(); page.wait_for_selector('.editor-area', timeout=8000); time.sleep(.5)
    content=page.locator('.editor-area').input_value()
    check('Files editor loads real server.properties text', 'server-port=25577' in content and 'online-mode=false' in content, content[:80])
    # edit & save
    page.locator('.editor-area').fill(content+'\n# mallard-edit-test')
    check('Files editor marks unsaved changes', page.locator('.pill:has-text("Unsaved changes")').count()==1)
    page.keyboard.press('Control+s'); page.wait_for_selector('.toast:has-text("Saved")', timeout=6000)
    real=open(os.path.join(TMP,'crafty','servers',SID,'server.properties'),encoding='utf-8').read()
    check('Files save writes to disk via backend', '# mallard-edit-test' in real)
    # revert local edit via restore content? remove line via UI and save
    page.locator('.editor-area').fill(real.replace('\n# mallard-edit-test',''))
    page.keyboard.press('Control+s'); time.sleep(.8)
    # create file
    page.click('button:has-text("New file")'); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.fill('.dialog-field input', 'mallard-notes.txt'); page.click('.dialog button:has-text("Create file")')
    check('Files new file appears in listing', wait(lambda: page.locator('.entry-row:has-text("mallard-notes.txt")').count()==1, 8))
    # rename file
    row=page.locator('.entry-row:has-text("mallard-notes.txt")')
    row.locator('button[title="Rename"]').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.fill('.dialog-field input', 'mallard-notes-renamed.txt'); page.click('.dialog button:has-text("Rename")')
    check('Files rename keeps file and renames on disk', wait(lambda: os.path.exists(os.path.join(TMP,'crafty','servers',SID,'mallard-notes-renamed.txt')), 8) and page.locator('.entry-row:has-text("mallard-notes-renamed.txt")').count()==1)
    # upload small file via API/UI hidden input
    up=os.path.join(TMP,'upload-test.txt'); open(up,'w').write('uploaded via mallard\n')
    page.set_input_files('input[type=file]', up)
    check('Files upload creates real file', wait(lambda: os.path.exists(os.path.join(TMP,'crafty','servers',SID,'upload-test.txt')), 8) and 'uploaded via mallard' in open(os.path.join(TMP,'crafty','servers',SID,'upload-test.txt')).read())
    # delete created files
    for fname in ['mallard-notes-renamed.txt','upload-test.txt']:
        r=page.locator(f'.entry-row:has-text("{fname}")')
        r.locator('button[title="Delete"]').click(); page.wait_for_selector('.dialog'); time.sleep(.3); page.click('.dialog button:has-text("Delete permanently")')
        check(f'Files delete removes {fname}', wait(lambda: not os.path.exists(os.path.join(TMP,'crafty','servers',SID,fname)), 8))
    # folder navigate plugins
    page.locator('.entry-row:has-text("plugins")').first.click(); time.sleep(.8)
    check('Files folder navigation updates breadcrumb', 'plugins' in page.locator('.crumbs').inner_text(), page.locator('.crumbs').inner_text())
    page.screenshot(path='shots/72-files-plugins-dark.png')

    # ---- Settings page
    page.click('button.nav-item:has-text("Settings & integrations")'); page.wait_for_url('**/settings**'); page.wait_for_selector('text=OpenMetrics', timeout=8000); time.sleep(1.2)
    text=page.locator('.page').inner_text()
    check('Settings shows account, theme and permissions sections', me_user in text if False else ('admin' in text and 'Appearance' in text and 'Permissions on' in text and 'Allowed' in text), text[:120])
    check('Settings lists OpenMetrics endpoints and integration statuses', '/metrics/' in text and '/metrics/host/' in text and f'/metrics/servers/{SID}/' in text and 'Basic mode' in text and 'Plan' in text and 'spark' in text)
    check('Settings shows honest Plan not connected and real spark integrated status', 'No Plan plugin detected' in text and 'spark profiler' in text.lower())
    page.screenshot(path='shots/73-settings-dark.png')
    # switch theme from settings
    page.locator('.theme-option:has-text("Light")').click(); time.sleep(.5)
    check('Settings theme switch sets light theme', page.evaluate('document.documentElement.dataset.theme')=='light')
    page.screenshot(path='shots/74-settings-light.png')
    page.locator('.theme-option:has-text("Dark")').click(); time.sleep(.3)
    # copy endpoint
    ctx.grant_permissions(['clipboard-read','clipboard-write'])
    page.locator('.endpoint .mini-btn').first.click(); time.sleep(.3)
    check('Settings copies OpenMetrics path to clipboard', page.evaluate('navigator.clipboard.readText()')=='/metrics/')

    # mobile settings/files quick overflow check
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/files', wait_until='networkidle'); page.wait_for_selector('.entry-row', timeout=8000); time.sleep(.6)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Files no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/75-mobile-files-dark.png')
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=OpenMetrics'); time.sleep(.8)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Settings no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/76-mobile-settings-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/host', wait_until='networkidle'); page.wait_for_selector('.spark', timeout=10000); time.sleep(1)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Host no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    check('no page errors in files/host/settings test', len(errs)==0, errs[:4])
    ctx.close(); browser.close()

# integrations API content
r=s.get(base+f'/api/v3/mallard/servers/{SID}/integrations'); d=r.json()['data']
check('integrations API reports bridge basic, endpoints, real spark detection and honest Plan unavailable', r.status_code==200 and d['bridge']['available'] is False and len(d['openmetrics'])==3 and d['plan']['integrated'] is False and d['spark']['integrated'] is True and 'spark' in d['spark']['reason'].lower(), (d['bridge'], d['plan'], d['spark']['integrated']))

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
