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
def backup_ids():
    return {p['id']:p for p in s.get(base+f'/api/v3/mallard/servers/{SID}/backups').json()['data']['policies']}
# cleanup leftovers
for pid, p in backup_ids().items():
    if p['name'].startswith('Mallard Test Policy'):
        s.delete(base+f'/api/v3/mallard/servers/{SID}/backups/{pid}')
pid=s.get(base+f'/api/v3/mallard/servers/{SID}/backups').json()['data']['policies'][0]['id']
r=v.patch(base+f'/api/v2/servers/{SID}/backups/backup/{pid}/', json={'max_backups':9}); check('viewer backup policy PATCH rejected 403', r.status_code==403, r.status_code)

# create/delete API permissions and validation
newp={'backup_name':'Mallard Test Policy API','backup_type':'zip_vault','max_backups':4,'compress':True,'shutdown':False,'before':'say before','after':'say after','excluded_dirs':['cache','logs/tmp']}
r=v.post(base+f'/api/v3/mallard/servers/{SID}/backups', json=newp); check('viewer backup policy create rejected 403', r.status_code==403, r.status_code)
r=requests.post(base+f'/api/v3/mallard/servers/{SID}/backups', json=newp, verify=False); check('unauth backup policy create rejected 403', r.status_code==403, r.status_code)
default_id=next(pid for pid,p in backup_ids().items() if p['default'])
r=s.delete(base+f'/api/v3/mallard/servers/{SID}/backups/{default_id}'); check('default policy delete rejected 405', r.status_code==405, (r.status_code, r.text[:100]))
for bad, name in [
    ({**newp,'backup_name':'ab'}, 'short policy name rejected 400'),
    ({**newp,'backup_type':'tar'}, 'unknown backup type rejected 400'),
    ({**newp,'max_backups':-1}, 'negative max_backups rejected 400'),
    ({**newp,'max_backups':True}, 'boolean max_backups rejected 400'),
    ({**newp,'before':'say one\nsay two'}, 'multiline before command rejected 400'),
    ({**newp,'excluded_dirs':['../secret']}, 'traversal excluded dir rejected 400'),
    ({**newp,'excluded_dirs':['C:/Windows']}, 'absolute excluded dir rejected 400'),
    ({**newp,'bogus':1}, 'unknown field rejected 400'),
]:
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/backups', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:120]))
r=s.post(base+f'/api/v3/mallard/servers/{SID}/backups', json=newp); check('admin creates backup policy via API', r.status_code==200 and r.json()['data'].get('id'), (r.status_code, r.text[:150]))
created_id=r.json()['data']['id']
pols=backup_ids(); pol=pols.get(created_id) or {}
check('created policy persisted with real fields and defaults', pol.get('name')=='Mallard Test Policy API' and pol.get('max_backups')==4 and pol.get('compress') is True and pol.get('shutdown') is False and pol.get('before')=='say before' and pol.get('excluded_dirs')==['cache','logs/tmp'] and pol.get('default') is False and pol.get('enabled') is True, pol)
r=s.post(base+f'/api/v3/mallard/servers/{SID}/backups', json=newp); check('duplicate policy name rejected 409', r.status_code==409, (r.status_code, r.text[:100]))
r=s.delete(base+f'/api/v3/mallard/servers/{SID}/backups/{created_id}'); check('admin deletes non-default policy via API', r.status_code==200 and created_id not in backup_ids(), (r.status_code, r.text[:100]))

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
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
    page.click('button:has-text("Edit policy")'); page.wait_for_selector('.modal'); time.sleep(.3)
    page.locator('.modal input[type=number]').fill('0'); page.fill('.modal input[placeholder="say Backup starting"]', '')
    page.click('.modal button:has-text("Save policy")'); page.wait_for_selector('.toast:has-text("Backup policy updated")', timeout=6000); time.sleep(.5)
    pol=s.get(base+f'/api/v2/servers/{SID}/backups/').json()[pid]
    check('Backup policy restored original values', pol['max_backups']==0 and pol['before']=='', {k:pol.get(k) for k in ['max_backups','before']})
    # default policy has no delete button
    check('Default policy has no Delete action', page.locator('.policy button:has-text("Delete")').count()==0)
    # UI create policy
    page.click('button:has-text("New policy")'); page.wait_for_selector('#create-policy-title'); time.sleep(.3)
    page.fill('input[placeholder="Nightly world"]', 'Mallard Test Policy UI')
    page.locator('.modal input[type=number]').fill('2')
    page.locator('.modal select').select_option('zip_vault')
    page.locator('.modal .check-row:has-text("Compress") input').check()
    page.fill('input[placeholder="say Backup starting"]', 'say ui-before')
    page.fill('input[placeholder="cache, logs"]', 'cache, logs/tmp')
    page.screenshot(path='shots/123-create-backup-policy-dark.png')
    page.click('.modal button:has-text("Create policy")')
    page.wait_for_selector('.toast:has-text("Created backup policy")', timeout=8000); time.sleep(.7)
    pol_ui=[p for p in backup_ids().values() if p['name']=='Mallard Test Policy UI']
    check('UI creates non-default backup policy persisted', len(pol_ui)==1 and pol_ui[0]['max_backups']==2 and pol_ui[0]['compress'] is True and pol_ui[0]['excluded_dirs']==['cache','logs/tmp'] and pol_ui[0]['default'] is False, pol_ui[0] if pol_ui else None)
    check('New policy appears with Delete action in UI', page.locator('.policy:has-text("Mallard Test Policy UI") button:has-text("Delete")').count()==1)
    page.locator('.policy:has-text("Mallard Test Policy UI") button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    dt=page.locator('.dialog').inner_text()
    check('Delete policy confirmation names policy and warns', 'Delete backup policy Mallard Test Policy UI?' in dt and 'linked' in dt and 'stay on disk' in dt, dt[:200])
    page.click('.dialog button:has-text("Delete policy")')
    check('UI deletes policy from UI and DB', wait(lambda: page.locator('.policy:has-text("Mallard Test Policy UI")').count()==0, 8) and not any(p['name']=='Mallard Test Policy UI' for p in backup_ids().values()))
    page.click('button:has-text("New policy")'); page.wait_for_selector('#create-policy-title'); time.sleep(.2)
    page.fill('input[placeholder="Nightly world"]', 'ab'); page.click('.modal button:has-text("Create policy")')
    page.wait_for_selector('.modal .form-error', timeout=5000); check('Create policy inline error appears', 'at least 3' in page.locator('.modal .form-error').inner_text())
    page.click('.modal button:has-text("Cancel")'); time.sleep(.3)
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Backups no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/124-mobile-backups-policy-dark.png')
    check('no page errors in backup policy test', len(errs)==0, errs[:3])
    c.close(); b.close()

# cleanup guarantee
for pid, p in backup_ids().items():
    if p['name'].startswith('Mallard Test Policy'):
        s.delete(base+f'/api/v3/mallard/servers/{SID}/backups/{pid}')

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
