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
def server_fields():
    d=s.get(base+f'/api/v2/servers/{SID}').json()['data']
    return {k:d.get(k) for k in ['executable_update_url','update_watcher']}
# cleanup leftovers
access=s.get(base+'/api/v3/mallard/access').json()['data']
for u in access['users']:
    if u['username']=='mallard_cfg': s.delete(base+f"/api/v2/users/{u['id']}/")
for r in access['roles']:
    if r['name'].lower()=='mallard updater': s.delete(base+f"/api/v2/roles/{r['id']}/")
# API permissions
r=v.get(base+f'/api/v3/mallard/servers/{SID}/update'); check('viewer GET update rejected 403', r.status_code==403, r.status_code)
r=v.patch(base+f'/api/v3/mallard/servers/{SID}/update', json={'update_watcher':True}); check('viewer PATCH update rejected 403', r.status_code==403, r.status_code)
r=requests.post(base+f'/api/v3/mallard/servers/{SID}/update/apply', verify=False); check('unauth apply rejected 403', r.status_code==403, r.status_code)
g=s.get(base+f'/api/v3/mallard/servers/{SID}/update').json()['data']
cats={c['id']:c for c in g['categories']}
paper=[t for t in cats.get('mc_java_servers',{}).get('types',[]) if t['id']=='paper']
check('GET update exposes real cached jar catalog', paper and '1.21.4' in paper[0]['versions'], (list(cats.keys()), len(paper[0]['versions']) if paper else 0))
check('GET update exposes real executable and initial source state', g['executable']=='server.jar' and g['has_update_url'] is False and g['update_watcher'] is False and g['superuser'] is True, {k:g.get(k) for k in ['executable','has_update_url','update_watcher','selected']})
# API validation
for bad, name in [
    ({'bogus':1}, 'unknown field rejected 400'),
    ({'update_watcher':'yes'}, 'non-boolean watcher rejected 400'),
    ({'category':'mc_java_servers','type':'paper'}, 'incomplete build selection rejected 400'),
    ({'category':'mc_java_servers','type':'paper','version':'9.9.9'}, 'unknown version rejected 400'),
    ({'executable_update_url':'http://example.com/server.jar'}, 'non-https custom URL rejected 400'),
    ({'executable_update_url':'https://example.com/a b'}, 'URL with whitespace rejected 400'),
    ({'category':'mc_java_servers','type':'paper','version':'1.21.4','executable_update_url':'https://example.com/x'}, 'selection + custom URL rejected 400'),
]:
    r=s.patch(base+f'/api/v3/mallard/servers/{SID}/update', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:120]))
r=s.post(base+f'/api/v3/mallard/servers/{SID}/update/apply'); check('apply without update URL rejected 400', r.status_code==400 and r.json().get('error')=='NO_UPDATE_URL', (r.status_code, r.text[:120]))
# non-superuser with CONFIG permission
r=s.post(base+'/api/v2/roles/', json={'name':'mallard updater','servers':[{'server_id':SID,'permissions':'00000010'}],'manager':None,'mfa_required':False})
access=s.get(base+'/api/v3/mallard/access').json()['data']
rlist=[x for x in access['roles'] if x['name'].lower()=='mallard updater']
rid=rlist[0]['id'] if rlist else None
r=s.post(base+'/api/v2/users/', json={'username':'mallard_cfg','password':'CfgUserPass!123','roles':[rid],'enabled':True,'superuser':False})
check('temporary config-user created for superuser guard test', r.status_code in (200,201), (r.status_code, r.text[:120]))
cu=requests.Session(); cu.verify=False; r=cu.post(base+'/api/v2/auth/login/', json={'username':'mallard_cfg','password':'CfgUserPass!123'}); check('config user can sign in', r.status_code==200, r.status_code)
time.sleep(1.5)
r=cu.get(base+f'/api/v3/mallard/servers/{SID}/update')
if r.status_code==403:
    time.sleep(1.2); cu.post(base+'/api/v2/auth/login/', json={'username':'mallard_cfg','password':'CfgUserPass!123'}); r=cu.get(base+f'/api/v3/mallard/servers/{SID}/update')
gd=r.json().get('data') or {}; check('config non-superuser can read update center', r.status_code==200 and gd.get('superuser') is False and gd.get('update_url') is None and gd.get('update_url_masked')=='', (r.status_code, r.text[:100]))
r=cu.patch(base+f'/api/v3/mallard/servers/{SID}/update', json={'update_watcher':True}); check('config non-superuser can toggle watcher', r.status_code==200 and server_fields()['update_watcher'] is True, (r.status_code, r.text[:120]))
r=cu.patch(base+f'/api/v3/mallard/servers/{SID}/update', json={'executable_update_url':'https://example.com/x.jar'}); check('config non-superuser custom URL rejected 403', r.status_code==403 and r.json().get('error')=='NOT_AUTHORIZED', (r.status_code, r.text[:120]))
s.patch(base+f'/api/v3/mallard/servers/{SID}/update', json={'update_watcher':False})

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/config', wait_until='networkidle'); page.wait_for_selector('.config-form', timeout=8000); time.sleep(.5)
    page.locator('.head-actions button:has-text("Update center")').click(); page.wait_for_url('**/update**'); page.wait_for_selector('.summary-grid', timeout=8000); time.sleep(.7)
    txt=page.locator('.page').inner_text()
    check('Config links to Mallard Update center page', page.locator('h1:has-text("Update center")').count()==1 and 'server.jar' in txt and 'minecraft-java' in txt, txt[:180])
    check('Update page shows real cached categories and versions', page.locator('.source-form select').first.locator('option').count()>=2 and page.locator('.source-form select').nth(1).locator('option').count()>=5 and page.locator('.source-form select').nth(2).locator('option').count()>=20)
    check('Initial source-empty state disables apply and explains why', page.locator('button:has-text("Apply update")').is_disabled() and 'No executable update source is configured' in txt)
    check('Watcher starts disabled for this server', page.locator('button:has-text("Enable watcher")').count()==1)
    page.screenshot(path='shots/120-update-center-dark.png')
    sels=page.locator('.source-form select')
    sels.nth(0).select_option('mc_java_servers')
    sels.nth(1).select_option('paper')
    sels.nth(2).select_option('1.21.4')
    check('Saving build selection is enabled after changing selects', not page.locator('button:has-text("Save update source")').is_disabled())
    page.click('button:has-text("Save update source")')
    page.wait_for_selector('.toast:has-text("Update source set")', timeout=8000); time.sleep(.8)
    txt=page.locator('.page').inner_text()
    check('UI saves real Paper 1.21.4 source and masks URL', 'paper 1.21.4' in txt and 'https://jars.arcadiatech.org/…' in txt, txt[:260])
    sf=server_fields(); check('Backend persists big-bucket URL for Paper 1.21.4', sf['executable_update_url']=='https://jars.arcadiatech.org/paper/1.21.4/paper.jar', sf)
    page.click('button:has-text("Enable watcher")')
    page.wait_for_selector('.toast:has-text("Update watcher enabled")', timeout=8000); time.sleep(.8)
    txt=page.locator('.page').inner_text()
    check('UI enables watcher and shows stored source', page.locator('button:has-text("Disable watcher")').count()==1 and server_fields()['update_watcher'] is True and ('Up to date' in txt or 'Update available' in txt))
    check('Apply button enabled when source and backup policy exist', not page.locator('button:has-text("Apply update")').is_disabled())
    page.screenshot(path='shots/121-update-source-saved-dark.png')
    page.click('button:has-text("Apply update")'); page.wait_for_selector('.dialog'); time.sleep(.3)
    dt=page.locator('.dialog').inner_text()
    check('Apply confirmation names server, executable, source and player impact', 'Apply executable update to Survival?' in dt and 'server.jar' in dt and 'jars.arcadiatech.org' in dt and ('players online' in dt or 'Server is currently stopped' in dt), dt[:220])
    page.click('.dialog button:has-text("Cancel")'); time.sleep(.4)
    check('Cancelling apply leaves update not queued', page.locator('.dialog').count()==0 and server_fields()['executable_update_url'].endswith('/paper/1.21.4/paper.jar'))
    page.fill('.custom-form input', 'http://insecure.example.com/server.jar')
    page.click('button:has-text("Save custom URL")'); page.wait_for_selector('.custom-form .form-error', timeout=6000); time.sleep(.3)
    check('Custom non-HTTPS URL shows inline error', 'https://' in page.locator('.custom-form .form-error').inner_text())
    page.fill('.custom-form input', 'https://example.com/custom/server.jar')
    page.click('button:has-text("Save custom URL")'); page.wait_for_selector('.toast:has-text("Custom update URL saved")', timeout=8000); time.sleep(.8)
    txt=page.locator('.page').inner_text()
    check('Superuser custom URL saves and is masked as custom source', 'https://example.com/…' in txt and 'Custom or unmatched source' in txt and server_fields()['executable_update_url']=='https://example.com/custom/server.jar', txt[:200])
    page.fill('.custom-form input', '')
    page.click('button:has-text("Save custom URL")'); page.wait_for_selector('.toast:has-text("Custom update URL cleared")', timeout=8000); time.sleep(.8)
    check('Clearing custom URL restores source-empty state and disables apply', server_fields()['executable_update_url']=='' and 'No executable update source is configured' in page.locator('.page').inner_text() and page.locator('button:has-text("Apply update")').is_disabled())
    page.click('button:has-text("Disable watcher")'); page.wait_for_selector('.toast:has-text("Update watcher disabled")', timeout=8000); time.sleep(.6)
    check('Watcher disabled restores original server settings', server_fields()['update_watcher'] is False and server_fields()['executable_update_url']=='', server_fields())
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Update center no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/122-mobile-update-dark.png')
    page.set_viewport_size({'width':1440,'height':900})
    vctx=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vctx.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+f'/mallard/servers/{SID}/update', wait_until='networkidle'); vp.wait_for_selector('text=Update center restricted', timeout=8000)
    check('Viewer sees honest restricted state on Update center', vp.locator('h2:has-text("Update center restricted")').count()==1)
    check('no page errors in update center test', len(errs)==0, errs[:3])
    vctx.close(); c.close(); b.close()

access=s.get(base+'/api/v3/mallard/access').json()['data']
for u in access['users']:
    if u['username']=='mallard_cfg': s.delete(base+f"/api/v2/users/{u['id']}/")
for r in s.get(base+'/api/v3/mallard/access').json()['data']['roles']:
    if r['name'].lower()=='mallard updater': s.delete(base+f"/api/v2/roles/{r['id']}/")
check('temporary config user and role cleaned up', not any(u['username']=='mallard_cfg' for u in s.get(base+'/api/v3/mallard/access').json()['data']['users']) and not any(r['name'].lower()=='mallard updater' for r in s.get(base+'/api/v3/mallard/access').json()['data']['roles']))

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
