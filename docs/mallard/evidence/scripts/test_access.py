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
r=v.get(base+'/api/v3/mallard/access'); check('viewer access endpoint rejected 403', r.status_code==403, r.status_code)
r=requests.get(base+'/api/v3/mallard/access', verify=False); check('unauth access endpoint rejected 403', r.status_code==403, r.status_code)
# cleanup any leftovers from previous attempts
access=s.get(base+'/api/v3/mallard/access').json()['data']
for role in access['roles']:
    if role['name'].lower()=='mallard test role': s.delete(base+f"/api/v2/roles/{role['id']}/")
for user in access['users']:
    if user['username'] in ('mallard_test_user','mallard_bad'): s.delete(base+f"/api/v2/users/{user['id']}/")

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=OpenMetrics'); time.sleep(.6)
    page.click('button.admin-row:has-text("Users & roles")'); page.wait_for_url('**/settings/access'); page.wait_for_selector('.user-row', timeout=8000); time.sleep(.7)
    txt=page.locator('.page').inner_text()
    low=txt.lower()
    check('Access page lists real users and roles', 'admin' in low and 'mallard viewer' in low and 'mallard operator' in low and 'superuser' in low, txt[:150])
    check('Access page shows per-server role permission masks', 'Survival: Logs' in txt or 'Survival:' in txt, txt[:250])
    page.screenshot(path='shots/100-access-dark.png')
    # create user
    page.click('button:has-text("Add user")'); page.wait_for_selector('.modal'); time.sleep(.3)
    page.fill('.modal input[placeholder="friend_name"]', 'mallard_test_user')
    page.fill('.modal input[type=password]', 'TestUserPass!123')
    page.locator('.check-card:has-text("Mallard Viewer") input').check()
    page.click('.modal button:has-text("Create user")')
    page.wait_for_selector('.user-row:has-text("mallard_test_user")', timeout=8000); time.sleep(.5)
    row=page.locator('.user-row:has-text("mallard_test_user")')
    check('UI creates user with assigned role', 'mallard viewer' in row.inner_text().lower() and 'Enabled' in row.inner_text(), row.inner_text()[:150])
    # new user can login and sees server (Logs only)
    nu=requests.Session(); nu.verify=False; r=nu.post(base+'/api/v2/auth/login/', json={'username':'mallard_test_user','password':'TestUserPass!123'}); check('New user can sign in through Crafty auth', r.status_code==200, r.status_code)
    rme=nu.get(base+'/api/v3/mallard/me', verify=False)
    if rme.status_code!=200:
        time.sleep(1); rme=nu.get(base+'/api/v3/mallard/me', verify=False)
    me_new=rme.json().get('data',{}); check('New user gets viewer server access from role', rme.status_code==200 and len(me_new.get('servers',[]))==1 and me_new['servers'][0]['permissions']['logs'] is True and me_new['servers'][0]['permissions']['commands'] is False, (rme.status_code, rme.text[:120], me_new.get('user')))
    # disable user
    row.locator('button:has-text("Disable")').click(); check('Toggle disables user in UI and API', wait(lambda: page.locator('.user-row:has-text("mallard_test_user") .pill:has-text("Disabled")').count()==1, 6) and s.get(base+'/api/v3/mallard/access').json()['data']['users'][[u['username'] for u in s.get(base+'/api/v3/mallard/access').json()['data']['users']].index('mallard_test_user')]['enabled'] is False)
    r=requests.post(base+'/api/v2/auth/login/', json={'username':'mallard_test_user','password':'TestUserPass!123'}, verify=False); check('Disabled user rejected on login', r.status_code in (401,403), (r.status_code, r.text[:80]))
    # delete user
    row=page.locator('.user-row:has-text("mallard_test_user")')
    row.locator('button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3); page.click('.dialog button:has-text("Delete user")')
    check('Delete user removes from UI and DB', wait(lambda: page.locator('.user-row:has-text("mallard_test_user")').count()==0, 8) and not any(u['username']=='mallard_test_user' for u in s.get(base+'/api/v3/mallard/access').json()['data']['users']))
    # create role
    page.click('button:has-text("Add role")'); page.wait_for_selector('.modal.wide'); time.sleep(.3)
    page.fill('.modal.wide input[placeholder="Moderator"]', 'Mallard Test Role')
    page.locator('.server-toggle:has-text("Survival") input').check(); time.sleep(.2)
    page.locator('.bit-check:has-text("Logs") input').check()
    page.locator('.bit-check:has-text("Files") input').check()
    page.screenshot(path='shots/101-role-form-dark.png')
    page.click('.modal.wide button:has-text("Create role")')
    wait(lambda: page.locator('.role-card:has-text("mallard test role")').count()==1, 8); time.sleep(.4)
    rt=page.locator('.role-card:has-text("mallard test role")').inner_text()
    check('UI creates role with server permission mask', 'Survival: Logs, Files' in rt, rt[:160])
    role=[r for r in s.get(base+'/api/v3/mallard/access').json()['data']['roles'] if r['name'].lower()=='mallard test role'][0]
    check('Created role persisted with 00100100-style mask', role['servers'][0]['permissions'][2]=='1' and role['servers'][0]['permissions'][5]=='1' and role['servers'][0]['permissions'][0]=='0', role['servers'])
    # edit role add Commands
    page.locator('.role-card:has-text("mallard test role") button:has-text("Edit")').click(); page.wait_for_selector('.modal.wide'); time.sleep(.3)
    page.locator('.bit-check:has-text("Commands") input').check(); page.click('.modal.wide button:has-text("Save changes")')
    check('Edit role updates permissions', wait(lambda: 'Commands' in page.locator('.role-card:has-text("mallard test role")').inner_text(), 8) and s.get(base+'/api/v3/mallard/access').json()['data']['roles'][[r['name'].lower() for r in s.get(base+'/api/v3/mallard/access').json()['data']['roles']].index('mallard test role')]['servers'][0]['permissions'][0]=='1')
    # delete role
    page.locator('.role-card:has-text("mallard test role") button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3); page.click('.dialog button:has-text("Delete role")')
    check('Delete role removes from UI and DB', wait(lambda: page.locator('.role-card:has-text("mallard test role")').count()==0, 8) and not any(r['name'].lower()=='mallard test role' for r in s.get(base+'/api/v3/mallard/access').json()['data']['roles']))
    # mobile
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Access no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/102-mobile-access-dark.png')
    # viewer page gate
    vctx=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vctx.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+'/mallard/settings/access', wait_until='networkidle'); vp.wait_for_selector('text=Superuser access required', timeout=8000)
    check('Non-superuser sees honest denied state on Access page', vp.locator('h2:has-text("Superuser access required")').count()==1)
    check('no page errors in access test', len(errs)==0, errs[:3])
    vctx.close(); c.close(); b.close()

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
