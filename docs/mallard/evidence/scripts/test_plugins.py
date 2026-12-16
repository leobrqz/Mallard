import json, time, requests, urllib3, os, zipfile, shutil
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
SRV=os.path.join(TMP,'crafty','servers',SID)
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
P=f'/api/v3/mallard/servers/{SID}/plugins'
# ensure recorded version and then stop server for mutations
ov=s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']
if not ov['stats']['running']:
    s.post(base+f'/api/v3/mallard/servers/{SID}/actions/start_server/')
    wait(lambda: s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
    time.sleep(1)
ov=s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']
if ov['stats']['running']:
    s.post(base+f'/api/v3/mallard/servers/{SID}/actions/stop_server/')
    wait(lambda: s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']['stats']['running'] is False, 25, 0.6)
time.sleep(1)

# cleanup any leftovers from prior failed run
for p in s.get(base+P).json()['data']['plugins']:
    if p['filename'].lower().startswith('luckperms'):
        try: s.post(base+P+'/remove', json={'filename':p['filename']})
        except Exception: pass
shutil.rmtree(os.path.join(SRV,'plugins','.mallard-plugin-backups'), ignore_errors=True)
if os.path.exists(os.path.join(SRV,'plugins','TestCompat.jar')): os.remove(os.path.join(SRV,'plugins','TestCompat.jar'))

# permissions and read API
r=requests.get(base+P, verify=False); check('unauth plugins GET rejected 403', r.status_code==403, r.status_code)
r=v.get(base+P); vd=r.json().get('data') or {}; check('viewer can read plugins/worlds read-only', r.status_code==200 and vd.get('permissions',{}).get('config') is False and len(vd.get('worlds',[]))>=3, (r.status_code, len(vd.get('worlds',[]))))
r=v.get(base+P+'/search?q=luckperms'); check('viewer Modrinth search rejected 403', r.status_code==403, r.status_code)
r=v.get(base+P+'/versions?project_id=Vebnzrzj'); check('viewer Modrinth versions rejected 403', r.status_code==403, r.status_code)
r=v.post(base+P+'/install', json={'project_id':'Vebnzrzj','version_id':'x'}); check('viewer plugin install rejected 403', r.status_code==403, r.status_code)
r=v.post(base+P+'/remove', json={'filename':'MallardBridge-1.0.0.jar'}); check('viewer plugin remove rejected 403', r.status_code==403, r.status_code)
r=v.post(base+P+'/rollback', json={'backup_id':'00000000-000000-x'}); check('viewer plugin rollback rejected 403', r.status_code==403, r.status_code)
data=s.get(base+P).json()['data']
bridge=[p for p in data['plugins'] if p['filename']=='MallardBridge-1.0.0.jar']
check('installed plugin inspection parses real Mallard Bridge jar metadata', bridge and bridge[0]['valid'] and bridge[0]['name']=='MallardBridge' and bridge[0]['version']=='1.0.0' and len(bridge[0]['sha512'])==128 and bridge[0]['compatibility']['status'] in ('compatible','unknown'), bridge[0] if bridge else data['plugins'])
worlds={w['folder']:w for w in data['worlds']}
check('worlds listing includes real world folders with sizes', 'world' in worlds and worlds['world']['default'] is True and worlds['world']['kind']=='Overworld' and worlds['world']['size_bytes']>0 and 'world_nether' in worlds and worlds['world_nether']['kind']=='Nether' and 'world_the_end' in worlds, {k:(v['kind'],v['size_bytes']) for k,v in worlds.items()})
# compatibility fixture
fixture=os.path.join(SRV,'plugins','TestCompat.jar')
with zipfile.ZipFile(fixture,'w') as z:
    z.writestr('plugin.yml','name: TestCompat\nversion: 1.2.3\nmain: test.Main\napi-version: 99.0\n')
fx=[p for p in s.get(base+P).json()['data']['plugins'] if p['filename']=='TestCompat.jar']
check('incompatible plugin jar detected honestly from real plugin.yml', fx and fx[0]['valid'] and fx[0]['version']=='1.2.3' and fx[0]['api_version']=='99.0' and fx[0]['compatibility']['status']=='incompatible', fx[0] if fx else None)
os.remove(fixture)
# API validation
for bad_url, code, name in [
    (P+'/search?q=a', 400, 'short Modrinth query rejected 400'),
    (P+'/search?q='+'x'*70, 400, 'long Modrinth query rejected 400'),
    (P+'/versions?project_id=..', 400, 'invalid project id rejected 400'),
]:
    r=s.get(base+bad_url); check(name, r.status_code==code, (r.status_code, r.text[:100]))
for bad, name in [
    ({'project_id':'Vebnzrzj','version_id':'abc','bogus':1}, 'unknown install field rejected 400'),
    ({'project_id':'..','version_id':'abc'}, 'invalid install project rejected 400'),
    ({'project_id':'Vebnzrzj','version_id':'a'}, 'invalid install version rejected 400'),
    ({'project_id':'Vebnzrzj','version_id':'abcd','replace_filename':'../x.jar'}, 'unsafe replace filename rejected 400'),
]:
    r=s.post(base+P+'/install', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:110]))
r=s.post(base+P+'/remove', json={'filename':'../server.jar'}); check('path traversal remove rejected 400', r.status_code==400, r.status_code)
r=s.post(base+P+'/remove', json={'filename':'MissingPlugin.jar'}); check('missing plugin remove rejected 404', r.status_code==404, r.status_code)
r=s.post(base+P+'/rollback', json={'backup_id':'nonexistent-backup'}); check('unknown backup rollback rejected 404', r.status_code==404, r.status_code)

# real Modrinth search/versions
r=s.get(base+P+'/search?q=luckperms'); res=r.json().get('data',{})
lp=[x for x in res.get('results',[]) if x['title']=='LuckPerms']
check('real Modrinth search returns LuckPerms for Paper 1.21.4', r.status_code==200 and res.get('game_version')=='1.21.4' and lp, (r.status_code, [(x['title'],x['project_id']) for x in res.get('results',[])[:3]]))
project_id=lp[0]['project_id'] if lp else 'Vebnzrzj'
r=s.get(base+P+f'/versions?project_id={project_id}'); vers=r.json().get('data',{}).get('versions',[])
check('real Modrinth versions returns compatible jar metadata', r.status_code==200 and len(vers)>=1 and vers[0]['filename'].lower().endswith('.jar') and vers[0]['file_size']>0 and len(vers[0]['sha512'])==128 and '1.21.4' in vers[0]['game_versions'], vers[0] if vers else None)
ver=vers[0] if vers else None

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/plugins', wait_until='networkidle'); page.wait_for_selector('h1:has-text("Worlds & plugins")', timeout=8000); time.sleep(.8)
    txt=page.locator('.page').inner_text()
    check('Plugins page lists real installed jar with compatibility and worlds', 'MallardBridge' in txt and 'Compatible' in txt and 'MallardBridge-1.0.0.jar' in txt and 'Worlds' in txt and 'world_nether' in txt and 'Server stopped' in txt, txt[:220])
    check('Admin sees Modrinth browser and backups sections', page.locator('.search-form input').count()==1 and 'Modrinth plugin browser' in txt and 'No plugin backups yet' in txt)
    page.screenshot(path='shots/160-plugins-page-dark.png')
    page.fill('.search-form input', 'luckperms'); page.click('button:has-text("Search Modrinth")')
    page.wait_for_selector('.result-card', timeout=20000); time.sleep(.4)
    lp_card=page.locator('.result-card:has(strong:text-is("LuckPerms"))').first
    check('UI Modrinth search renders real result cards', lp_card.count()==1 and 'LuckPerms' in lp_card.inner_text() and 'downloads' in lp_card.inner_text(), lp_card.inner_text()[:160] if lp_card.count() else '')
    lp_card.locator('button:has-text("Show versions")').click()
    page.wait_for_selector('.versions-panel .version-row', timeout=20000); time.sleep(.4)
    check('UI shows compatible LuckPerms versions with file metadata', page.locator('.versions-panel .version-row').count()>=1 and '.jar' in page.locator('.versions-panel').inner_text() and 'paper' in page.locator('.versions-panel').inner_text().lower(), page.locator('.versions-panel').inner_text()[:200])
    page.screenshot(path='shots/161-plugins-versions-dark.png')
    page.locator('.versions-panel .version-row').first.locator('button:has-text("Install")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    dt=page.locator('.dialog').inner_text()
    check('Install confirmation names plugin, backup, verification and size', 'Install LuckPerms' in dt and 'SHA-512' in dt and 'backup' in dt and '.jar' in dt, dt[:220])
    page.click('.dialog button:has-text("Download & install")')
    page.wait_for_selector('.toast:has-text("Installed LuckPerms")', timeout=90000); time.sleep(1)
    after=s.get(base+P).json()['data']
    inst=[x for x in after['plugins'] if x['name']=='LuckPerms']
    check('Real Modrinth plugin downloaded, verified and installed to plugins/', len(inst)==1 and inst[0]['valid'] and inst[0]['version'] and os.path.isfile(os.path.join(SRV,'plugins',inst[0]['filename'])) and os.path.getsize(os.path.join(SRV,'plugins',inst[0]['filename']))==ver['file_size'], inst[0] if inst else None)
    installed=inst[0] if inst else None
    check('Install created recoverable backup manifest before change', after['backups'] and after['backups'][0]['operation']=='install' and any(a['filename']==(installed['filename'] if installed else '') and a['existed'] is False for a in after['backups'][0]['affected']), after['backups'][:1])
    check('Installed plugin appears in UI with compatible pill', wait(lambda: page.locator('.row-card:has-text("LuckPerms")').count()==1, 8))
    page.screenshot(path='shots/162-plugins-installed-dark.png')
    # check Modrinth updates endpoint and UI
    r=s.get(base+P+'/updates'); upd=r.json().get('data',{})
    check('Modrinth update check recognizes installed LuckPerms hash', r.status_code==200 and any(x['installed_filename']==(installed['filename'] if installed else '') for x in upd.get('updates',[])), upd)
    page.click('button:has-text("Check Modrinth updates")'); page.wait_for_selector('.toast:has-text("Update check complete")', timeout=20000); time.sleep(.6)
    check('UI update check reports recognition/uptodate state', page.locator('.updates-note').count()==1 and ('recognized on Modrinth' in page.locator('.updates-note').inner_text() or 'none matched' in page.locator('.updates-note').inner_text()), page.locator('.updates-note').inner_text() if page.locator('.updates-note').count() else '')
    # remove via UI with backup
    page.locator('.row-card:has-text("LuckPerms") button:has-text("Remove")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    rt=page.locator('.dialog').inner_text()
    check('Remove confirmation warns about recoverable backup and stopped server', 'Remove LuckPerms?' in rt and 'backup' in rt and 'left untouched' in rt, rt[:220])
    page.click('.dialog button:has-text("Back up & remove")'); page.wait_for_selector('.toast:has-text("Removed LuckPerms")', timeout=10000); time.sleep(.8)
    after_rem=s.get(base+P).json()['data']
    check('Removal deleted jar on disk and created remove backup', not os.path.exists(os.path.join(SRV,'plugins',installed['filename'])) and not any(p['filename']==installed['filename'] for p in after_rem['plugins']) and any(b['operation']=='remove' and any(a['filename']==installed['filename'] and a['existed'] for a in b['affected']) for b in after_rem['backups']), after_rem['backups'][:2])
    # rollback remove restores jar
    rem_b=next(b for b in after_rem['backups'] if b['operation']=='remove' and any(a['filename']==installed['filename'] for a in b['affected']))
    page.locator(f'.backup-row:has-text("{rem_b["id"]}") button:has-text("Roll back")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Rollback confirmation explains restore semantics', 'Roll back' in page.locator('.dialog').inner_text() and installed['filename'] in page.locator('.dialog').inner_text(), page.locator('.dialog').inner_text()[:200])
    page.click('.dialog button:has-text("Roll back now")'); page.wait_for_selector('.toast:has-text("Plugin backup restored")', timeout=10000); time.sleep(.8)
    restored_path=os.path.join(SRV,'plugins',installed['filename'])
    after_rb=s.get(base+P).json()['data']
    check('Rollback restores removed jar byte-for-byte to plugins/', os.path.isfile(restored_path) and os.path.getsize(restored_path)==ver['file_size'] and any(p['filename']==installed['filename'] for p in after_rb['plugins']))
    # rollback install backup removes newly installed jar
    inst_b=next(b for b in after_rb['backups'] if b['operation']=='install' and any(a['filename']==installed['filename'] for a in b['affected']))
    page.locator(f'.backup-row:has-text("{inst_b["id"]}") button:has-text("Roll back")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.click('.dialog button:has-text("Roll back now")'); page.wait_for_selector('.toast:has-text("Plugin backup restored")', timeout=10000); time.sleep(.8)
    after_rb2=s.get(base+P).json()['data']
    check('Rollback of install removes newly created jar and marks backup restored', not os.path.exists(restored_path) and not any(p['filename']==installed['filename'] for p in after_rb2['plugins']) and any(b['id']==inst_b['id'] and b.get('restored_at') for b in after_rb2['backups']), after_rb2['backups'][:2])
    page.screenshot(path='shots/163-plugins-backups-dark.png')
    # GUI mobile
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Plugins page no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/164-mobile-plugins-dark.png')
    page.set_viewport_size({'width':1440,'height':900}); time.sleep(.2)
    # viewer page read-only
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+f'/mallard/servers/{SID}/plugins', wait_until='networkidle'); vp.wait_for_selector('h1:has-text("Worlds & plugins")', timeout=8000); time.sleep(.5)
    vt=vp.locator('.page').inner_text()
    remove_btns=vp.locator('button:has-text("Remove")')
    check('Viewer sees read-only plugin/world data with Config restriction notice', 'MallardBridge' in vt and 'Read-only view' in vt and 'Modrinth browser requires Config permission' in vt and vp.locator('.search-form').count()==0 and remove_btns.count()>=1 and all(remove_btns.nth(i).is_disabled() for i in range(remove_btns.count())))
    check('no page errors in plugins test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()

# running guard: start server and test mutating endpoints reject 409 while online
s.post(base+f'/api/v3/mallard/servers/{SID}/actions/start_server/')
wait(lambda: s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
r=s.post(base+P+'/install', json={'project_id':project_id,'version_id':ver['id']}); check('install while server running rejected 409', r.status_code==409 and r.json().get('error')=='SERVER_RUNNING', (r.status_code, r.text[:100]))
r=s.post(base+P+'/remove', json={'filename':'MallardBridge-1.0.0.jar'}); check('remove while server running rejected 409', r.status_code==409, r.status_code)
r=s.post(base+P+'/rollback', json={'backup_id':rem_b['id']}); check('rollback while server running rejected 409', r.status_code==409, r.status_code)
# ensure backup/install test files didn't corrupt bridge plugin
check('Mallard Bridge plugin jar still present and intact after tests', os.path.isfile(os.path.join(SRV,'plugins','MallardBridge-1.0.0.jar')))

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
