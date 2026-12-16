import json, time, requests, urllib3, pyotp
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
# cleanup leftovers
def cleanup_sec_user():
    access=s.get(base+'/api/v3/mallard/access').json()['data']
    for u in access['users']:
        if u['username']=='mallard_sec':
            keys=s.get(base+f"/api/v2/users/{u['id']}/key/").json().get('data',[])
            for k in keys:
                s.delete(base+f"/api/v2/users/{u['id']}/key/{k['id']}/")
            # keys may be orphaned under this numeric id even after user removal
            s.delete(base+f"/api/v2/users/{u['id']}/")
    # remove any orphaned api keys visible through deleted user id range by checking known user id
    return
access=s.get(base+'/api/v3/mallard/access').json()['data']
for u in access['users']:
    if u['username']=='mallard_sec':
        for k in s.get(base+f"/api/v2/users/{u['id']}/key/").json().get('data',[]):
            s.delete(base+f"/api/v2/users/{u['id']}/key/{k['id']}/")
        s.delete(base+f"/api/v2/users/{u['id']}/")
viewer_role=next((r['id'] for r in access['roles'] if r['name'].lower()=='mallard viewer'), None)
check('viewer role exists for security test user', viewer_role is not None, viewer_role)
r=s.post(base+'/api/v2/users/', json={'username':'mallard_sec','password':'SecUserPass!123','roles':[viewer_role],'enabled':True,'superuser':False})
check('temporary user created', r.status_code in (200,201), (r.status_code, r.text[:120]))
access=s.get(base+'/api/v3/mallard/access').json()['data']
uid=str(next(u['id'] for u in access['users'] if u['username']=='mallard_sec'))
r=requests.get(base+'/api/v3/mallard/security', verify=False); check('unauth security endpoint rejected 403', r.status_code==403, r.status_code)

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    time.sleep(1.2)
    page.goto(base+'/mallard/login', wait_until='networkidle'); page.fill('input[name=username]','mallard_sec'); page.fill('input[name=password]','SecUserPass!123'); page.click('button[type=submit]')
    page.wait_for_url('**/overview**', timeout=10000); time.sleep(.6)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=Security, MFA & API keys', timeout=8000); time.sleep(.4)
    page.click('button:has-text("Security, MFA & API keys")'); page.wait_for_url('**/settings/security**'); page.wait_for_selector('h1:has-text("Security")', timeout=8000); time.sleep(.7)
    txt=page.locator('.page').inner_text()
    check('Security page opens for signed-in non-superuser', 'API keys' in txt and 'Authenticator app (TOTP)' in txt and 'Passkeys' in txt and '0 API keys' in txt, txt[:180])
    sec_state=page.evaluate("fetch('/api/v3/mallard/security',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data)")
    check('Security API hides secrets and reports real account state', sec_state['user']['username']=='mallard_sec' and sec_state['user']['superuser'] is False and sec_state['api_keys']==[] and sec_state['totp']==[] and 'api_token' not in json.dumps(sec_state), sec_state)
    if not sec_state['passkeys_enabled']:
        check('Passkeys disabled state is honest and links Panel configuration', 'Disabled on server' in txt and 'Panel configuration' in txt)
    else:
        check('Passkey registration form shown when enabled', page.locator('.passkey-form').count()==1)
    page.screenshot(path='shots/129-security-empty-dark.png')

    # API key creation UI
    page.click('button:has-text("Create API key")'); page.wait_for_selector('#key-modal-title'); time.sleep(.3)
    check('Create key modal shows superuser full-access option hidden for non-superuser', page.locator('.modal .check-row:has-text("Full access")').count()==0 and page.locator('.modal .bit-grid').first.locator('input[type=checkbox]').count()==8)
    page.fill('input[placeholder="Prometheus scraper"]', 'Security Test Key')
    page.locator('.modal .bit-grid.crafty input').first.is_disabled()
    check('Non-superuser Crafty admin permission bits disabled', page.locator('.modal .bit-grid.crafty input').first.is_disabled())
    page.screenshot(path='shots/130-security-key-form-dark.png')
    page.click('.modal button:has-text("Create key")')
    page.wait_for_selector('#secret-modal-title:has-text("API token for Security Test Key")', timeout=8000); time.sleep(.4)
    tok=page.locator('.secret-output').input_value()
    check('Created API key token is shown once and looks like a JWT', len(tok)>60 and tok.count('.')==2, len(tok))
    page.screenshot(path='shots/131-security-token-dark.png')
    page.click('.secret-modal button:has-text("Copy token")'); time.sleep(.2)
    page.click('.secret-modal button:has-text("close")'); time.sleep(.5)
    txt=page.locator('.page').inner_text(); html=page.content()
    check('Key list shows created key and page no longer contains token', 'Security Test Key' in txt and 'Key #' in txt and tok not in txt and tok not in html, txt[:180])
    check('Saved token authenticates external client as this user', requests.get(base+'/api/v3/mallard/me', headers={'Authorization':'Bearer '+tok}, verify=False).json().get('data',{}).get('user',{}).get('username')=='mallard_sec')
    r=requests.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', headers={'Authorization':'Bearer '+tok}, json={'command':'list'}, verify=False)
    check('API key remains limited by account role (no Commands permission)', r.status_code==403, (r.status_code, r.text[:100]))
    r=requests.patch(base+f'/api/v2/users/{uid}/key/', headers={'Authorization':'Bearer '+tok}, json={'name':'Escalate Key','server_permissions_mask':'11111111','crafty_permissions_mask':'111','full_access':True}, verify=False)
    check('API key session cannot mint another key', r.status_code in (401,403), (r.status_code, r.text[:100]))
    # reveal token flows through confirmation
    page.locator('.key-row:has-text("Security Test Key") button:has-text("Issue token")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Token reissue asks confirmation and names key', 'Issue an API token for Security Test Key?' in page.locator('.dialog').inner_text())
    page.click('.dialog button:has-text("Generate token")')
    page.wait_for_selector('#secret-modal-title:has-text("API token for Security Test Key")', timeout=8000); time.sleep(.3)
    tok2=page.locator('.secret-output').input_value(); check('Reissued token shown in secret dialog', len(tok2)>60)
    page.click('.secret-modal button:has-text("close")'); time.sleep(.4)
    # delete key
    page.locator('.key-row:has-text("Security Test Key") button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Delete key confirmation warns tokens stop immediately', 'Delete API key Security Test Key?' in page.locator('.dialog').inner_text() and 'stops authenticating' in page.locator('.dialog').inner_text())
    page.click('.dialog button:has-text("Delete key")')
    check('Key deleted from UI and backend', wait(lambda: page.locator('.key-row:has-text("Security Test Key")').count()==0, 8) and page.locator('text=No API keys yet').count()==1)
    r=requests.get(base+'/api/v3/mallard/me', headers={'Authorization':'Bearer '+tok2}, verify=False)
    check('Deleted key token no longer authenticates', r.status_code in (401,403), (r.status_code, r.text[:100]))

    # TOTP enrollment
    page.click('button:has-text("Add authenticator app")'); page.wait_for_selector('#totp-modal-title', timeout=8000); time.sleep(.4)
    setup=page.locator('.secret-box .secret-value').all_inner_texts()
    secret=setup[0].strip(); uri=setup[1].strip()
    check('TOTP setup shows secret and otpauth URI', len(secret)>=16 and uri.startswith('otpauth://totp/Mallard%3Amallard_sec?secret=') and secret in uri, (len(secret), uri[:60]))
    page.screenshot(path='shots/132-security-totp-setup-dark.png')
    page.fill('input[placeholder="Phone authenticator"]', 'Test Phone')
    page.fill('.code-input', '000000')
    page.click('.modal button:has-text("Verify")'); page.wait_for_selector('.modal .form-error', timeout=6000); time.sleep(.2)
    check('Wrong TOTP code rejected with inline error', page.locator('#totp-modal-title').count()==1 and page.locator('.modal .form-error').count()==1)
    code=pyotp.TOTP(secret).now()
    page.fill('.code-input', code)
    page.click('.modal button:has-text("Verify")')
    page.wait_for_selector('#secret-modal-title:has-text("Recovery codes")', timeout=8000); time.sleep(.4)
    codes=[x.strip() for x in page.locator('.secret-output').input_value().splitlines() if x.strip()]
    check('MFA verified and six recovery codes issued once', len(codes)==6 and all('-' in c for c in codes), (len(codes), codes[:1]))
    page.screenshot(path='shots/133-security-recovery-codes-dark.png')
    page.click('.secret-modal button:has-text("close")'); time.sleep(.6)
    txt=page.locator('.page').inner_text(); html=page.content()
    diag={'method': 'Test Phone' in txt, 'count': 'Recovery codes remaining:' in txt and '6' in txt, 'secret_txt': secret in txt, 'secret_html': secret in html, 'code_html': codes[0] in html}
    check('Page lists active TOTP method and no secret/recovery values remain', diag['method'] and diag['count'] and not diag['secret_txt'] and not diag['secret_html'] and not diag['code_html'], diag)
    sec_state=page.evaluate("fetch('/api/v3/mallard/security',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data)")
    check('Backend security state shows TOTP method and recovery count', len(sec_state['totp'])==1 and sec_state['totp'][0]['name']=='Test Phone' and sec_state['recovery_code_count']==6, sec_state['totp'])

    # MFA login requirement and TOTP login in fresh context
    c2=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); p2=c2.new_page(); errs2=[]
    p2.on('pageerror', lambda e: errs2.append(str(e)))
    p2.goto(base+'/mallard/login', wait_until='networkidle'); p2.fill('input[name=username]','mallard_sec'); p2.fill('input[name=password]','SecUserPass!123'); p2.click('button[type=submit]')
    wait(lambda: p2.locator('input[name=totp]').count()==1, 8); time.sleep(.3)
    check('Password-only login now reveals MFA field with error (no session)', p2.locator('input[name=totp]').count()==1 and '/login' in p2.url and p2.locator('.login-error').count()==1)
    p2.screenshot(path='shots/134-login-mfa-dark.png')
    p2.locator('.mfa-row select').select_option('totp')
    p2.fill('input[name=totp]', pyotp.TOTP(secret).now()); p2.click('button[type=submit]')
    p2.wait_for_url('**/overview**', timeout=10000); check('TOTP code completes Mallard sign-in', '/overview' in p2.url)
    p2.goto(base+'/mallard/settings/security', wait_until='networkidle'); p2.wait_for_selector('h1:has-text("Security")', timeout=8000)
    # renew recovery codes from p2
    p2.click('button:has-text("Regenerate recovery codes")'); p2.wait_for_selector('.dialog'); time.sleep(.3)
    check('Recovery code renewal requires confirmation', 'Regenerate recovery codes?' in p2.locator('.dialog').inner_text())
    p2.click('.dialog button:has-text("Regenerate codes")')
    p2.wait_for_selector('#secret-modal-title:has-text("New recovery codes")', timeout=8000); time.sleep(.3)
    new_codes=[x.strip() for x in p2.locator('.secret-output').input_value().splitlines() if x.strip()]
    check('Renewal issues six fresh recovery codes', len(new_codes)==6 and set(new_codes)!=set(codes), (len(new_codes), new_codes[0] if new_codes else ''))
    p2.click('.secret-modal button:has-text("close")'); time.sleep(1.2)
    sec_state2=requests.Session(); sec_state2.verify=False
    # use p2 session cookie through page context to check backend renewal count
    cnt=p2.evaluate("fetch('/api/v3/mallard/security',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data.recovery_code_count)")
    check('Renewed recovery code count persisted', cnt==6, cnt)

    # backup code login fresh context
    c3=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); p3=c3.new_page(); p3.goto(base+'/mallard/login', wait_until='networkidle'); p3.fill('input[name=username]','mallard_sec'); p3.fill('input[name=password]','SecUserPass!123'); p3.click('button[type=submit]')
    wait(lambda: p3.locator('input[name=totp]').count()==1, 8); p3.locator('.mfa-row select').select_option('backup_code'); p3.fill('input[name=totp]', new_codes[0]); p3.click('button[type=submit]')
    p3.wait_for_url('**/overview**', timeout=10000); check('Backup recovery code completes Mallard sign-in', '/overview' in p3.url)
    p3.goto(base+'/mallard/settings/security', wait_until='networkidle'); p3.wait_for_selector('h1:has-text("Security")', timeout=8000); time.sleep(.5)
    cnt2=p3.evaluate("fetch('/api/v3/mallard/security',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data.recovery_code_count)")
    check('Used backup code is burned (count 5)', cnt2==5, cnt2)

    # remove TOTP from p3
    p3.click('button:has-text("Remove")'); p3.wait_for_selector('.dialog'); time.sleep(.3); p3.click('.dialog button:has-text("Remove method")')
    check('TOTP method removed from UI and backend', wait(lambda: p3.locator('.method-row:has-text("Test Phone")').count()==0, 8) and 'MFA is not enabled for this account' in p3.locator('.page').inner_text())
    # password-only login works again
    c4=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); p4=c4.new_page(); p4.goto(base+'/mallard/login', wait_until='networkidle'); p4.fill('input[name=username]','mallard_sec'); p4.fill('input[name=password]','SecUserPass!123'); p4.click('button[type=submit]')
    p4.wait_for_url('**/overview**', timeout=10000); check('Password-only login succeeds after MFA removal', '/overview' in p4.url)
    p4.set_viewport_size({'width':390,'height':844}); p4.goto(base+'/mallard/settings/security', wait_until='networkidle'); p4.wait_for_selector('h1:has-text("Security")', timeout=8000); time.sleep(.4)
    sw=p4.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Security page no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    p4.screenshot(path='shots/135-mobile-security-dark.png')
    check('no page errors in security test', len(errs)==0 and len(errs2)==0, (errs[:2], errs2[:2]))
    c4.close(); c3.close(); c2.close(); c.close(); b.close()

# cleanup user and any keys
for k in s.get(base+f'/api/v2/users/{uid}/key/').json().get('data',[]):
    s.delete(base+f'/api/v2/users/{uid}/key/{k["id"]}/')
s.delete(base+f'/api/v2/users/{uid}/')
left=[u for u in s.get(base+'/api/v3/mallard/access').json()['data']['users'] if u['username']=='mallard_sec']
check('temporary security user cleaned up', len(left)==0)
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
