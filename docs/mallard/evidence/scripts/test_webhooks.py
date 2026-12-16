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

s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
SECRET='SUPERSECRETTOKEN123'
def payload(**kw):
    d={'name':'Ops Discord','webhook_type':'Discord','url':f'https://discord.com/api/webhooks/1/{SECRET}','bot_name':'Mallard','cycle':False,'triggers':['start_server','stop_server'],'body':'','color':'#10b981','enabled':True}
    d.update(kw); d.pop('cycle',None); return d
r=v.get(base+f'/api/v3/mallard/servers/{SID}/webhooks'); check('viewer webhooks GET 403', r.status_code==403, r.status_code)
r=v.post(base+f'/api/v3/mallard/servers/{SID}/webhooks', json=payload()); check('viewer webhook create 403', r.status_code==403, r.status_code)
r=requests.get(base+f'/api/v3/mallard/servers/{SID}/webhooks', verify=False); check('unauth webhooks 403', r.status_code==403, r.status_code)
for bad, name in [
    (payload(url='ftp://example.com/x'), 'non-http URL rejected 400'),
    (payload(triggers=[]), 'empty triggers rejected 400'),
    (payload(webhook_type='Nope'), 'unknown provider rejected 400'),
    (payload(triggers=['bogus']), 'unknown trigger rejected 400'),
    (payload(color='green'), 'bad color rejected 400'),
]:
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/webhooks', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:80]))
# create via API, check masking, update, delete
r=s.post(base+f'/api/v3/mallard/servers/{SID}/webhooks', json=payload()); check('create webhook via API', r.status_code==200 and r.json()['data'].get('id'), r.text[:120]); wid=r.json()['data']['id']
lst=s.get(base+f'/api/v3/mallard/servers/{SID}/webhooks').json()['data']
raw=json.dumps(lst)
check('webhook URL secret never returned to browser', SECRET not in raw and any(w['url_masked'].startswith('https://discord.com/') and w['url_masked'].endswith('/…') for w in lst['webhooks']), [w['url_masked'] for w in lst['webhooks']])
check('webhook API exposes providers and real event list', 'Discord' in lst['providers'] and any(e['id']=='backup_server' and 'backup_status' in e['variables'] for e in lst['events']))
r=s.patch(base+f'/api/v3/mallard/servers/{SID}/webhooks/{wid}', json={'enabled':False}); check('toggle webhook via PATCH', r.status_code==200 and s.get(base+f'/api/v3/mallard/servers/{SID}/webhooks').json()['data']['webhooks'][0]['enabled'] is False)
r=s.patch(base+f'/api/v3/mallard/servers/{SID}/webhooks/{wid}', json={'name':'Renamed API','triggers':['backup_server']}); d=s.get(base+f'/api/v3/mallard/servers/{SID}/webhooks').json()['data']['webhooks'][0]
check('partial PATCH keeps stored URL and updates fields', r.status_code==200 and d['name']=='Renamed API' and d['triggers']==['backup_server'] and d['has_url'] is True)
r=s.delete(base+f'/api/v3/mallard/servers/{SID}/webhooks/{wid}'); check('delete webhook via API', r.status_code==200 and s.get(base+f'/api/v3/mallard/servers/{SID}/webhooks').json()['data']['webhooks']==[])

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.click('button.nav-item:has-text("Webhooks")'); page.wait_for_url('**/webhooks**'); page.wait_for_selector('.page', timeout=8000); time.sleep(.8)
    check('Webhooks page shows empty state', page.locator('.empty-state h2:has-text("No webhooks configured")').count()==1)
    page.screenshot(path='shots/95-webhooks-empty-dark.png')
    page.click('button:has-text("Add first webhook")'); page.wait_for_selector('.modal'); time.sleep(.3)
    page.fill('.modal input[placeholder="Ops Discord"]', 'Ops Discord UI')
    page.fill('.modal input[type=password]', f'https://discord.com/api/webhooks/42/{SECRET}')
    page.fill('.modal textarea', 'Server {server_name} event {event_type}')
    page.screenshot(path='shots/96-webhook-form-dark.png')
    page.click('.modal button:has-text("Create webhook")')
    page.wait_for_selector('.hook:has-text("Ops Discord UI")', timeout=8000); time.sleep(.5)
    text=page.locator('.page').inner_text(); html=page.content()
    check('UI creates webhook with masked URL and no secret leakage', 'https://discord.com/…' in text and SECRET not in text and SECRET not in html, text[:180])
    check('New webhook defaults show real triggers and enabled state', page.locator('.hook .trigger-tag').count()>=3 and page.locator('.hook .pill-ok:has-text("Enabled")').count()==1)
    page.screenshot(path='shots/97-webhooks-list-dark.png')
    page.locator('.hook:has-text("Ops Discord UI") .toggle-btn').click()
    check('UI toggle disables webhook', wait(lambda: page.locator('.hook:has-text("Ops Discord UI") .pill:has-text("Disabled")').count()==1, 6))
    page.locator('.hook:has-text("Ops Discord UI") button:has-text("Edit")').click(); page.wait_for_selector('.modal'); time.sleep(.3)
    check('Edit form keeps URL write-only (empty input, masked hint)', page.locator('.modal input[type=password]').input_value()=='' and 'https://discord.com/…' in page.locator('.modal').inner_text())
    page.fill('.modal input[placeholder="Ops Discord"]', 'Ops Discord Edited')
    page.locator('.trigger-check:has-text("Backup finished") input').check()
    page.locator('.check-row input[type=checkbox]').check()
    page.click('.modal button:has-text("Save changes")')
    page.wait_for_selector('.hook:has-text("Ops Discord Edited")', timeout=8000); time.sleep(.4)
    txt=page.locator('.hook:has-text("Ops Discord Edited")').inner_text()
    check('UI edit updates name, triggers and re-enables webhook', 'Backup finished' in txt and 'Enabled' in txt and 'Disabled' not in txt, txt[:180])
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Webhooks no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/98-mobile-webhooks-dark.png')
    page.set_viewport_size({'width':1440,'height':900}); time.sleep(.3)
    page.locator('.hook:has-text("Ops Discord Edited") button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Delete webhook confirmation names target and masked URL', 'Delete Ops Discord Edited?' in page.locator('.dialog').inner_text() and 'https://discord.com/…' in page.locator('.dialog').inner_text())
    page.click('.dialog button:has-text("Delete webhook")')
    check('Delete removes webhook from UI and DB', wait(lambda: page.locator('.hook').count()==0, 8) and s.get(base+f'/api/v3/mallard/servers/{SID}/webhooks').json()['data']['webhooks']==[])
    check('no page errors in webhooks test', len(errs)==0, errs[:3])
    c.close(); b.close()

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
