import json, time, os, subprocess, shutil, requests, urllib3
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
            v=cond()
            if v: return v
        except Exception: pass
        time.sleep(step)
    return False

s=requests.Session(); s.verify=False
s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    ctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True)
    page=ctx.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(1)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)

    # ---- Players page
    page.click('button.nav-item:has-text("Players")'); page.wait_for_url('**/players**'); page.wait_for_selector('.player-item', timeout=10000); time.sleep(1)
    names=page.locator('.player-item .player-name').all_inner_texts()
    check('Players page lists both real online players', 'Alex' in names and 'Steve' in names, names)
    check('Players page marks real operator Alex from ops.json', page.locator('.player-item:has-text("Alex") .op-pill').count()==1)
    check('Players page reads real empty banned list', page.locator('text=No banned players').count()==1)
    page.screenshot(path='shots/40-players-dark.png')

    # Op / Deop Steve via UI
    row=page.locator('.player-item:has-text("Steve")')
    row.get_by_role('button', name='Op', exact=True).click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Op confirmation names target and player', 'Grant operator to Steve?' in page.locator('.dialog').inner_text() and 'Survival' in page.locator('.dialog').inner_text())
    page.click('.dialog button:has-text("Grant operator")')
    check('Op command updates ops.json and UI', wait(lambda: page.locator('.player-item:has-text("Steve") .op-pill').count()==1, 15), page.locator('.player-item:has-text("Steve")').inner_text())
    row=page.locator('.player-item:has-text("Steve")')
    row.get_by_role('button', name='Deop', exact=True).click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.click('.dialog button:has-text("Remove operator")')
    check('Deop command removes operator from Steve', wait(lambda: page.locator('.player-item:has-text("Steve") .op-pill').count()==0, 15))

    # Ban Steve with reason -> banned list -> unban
    row=page.locator('.player-item:has-text("Steve")')
    row.get_by_role('button', name='Ban', exact=True).click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    dlg=page.locator('.dialog').inner_text()
    check('Ban dialog asks for optional reason', 'Reason (optional)' in dlg and 'Ban Steve?' in dlg)
    page.fill('.dialog-field input', 'Griefing test'); page.click('.dialog button:has-text("Ban player")')
    check('Ban command adds Steve to banned-players.json list', wait(lambda: page.locator('.ban-table tbody tr:has-text("Steve")').count()==1, 20), page.locator('.ban-table').inner_text()[:200] if page.locator('.ban-table').count() else 'no table')
    check('Ban reason and source shown from banned-players.json', 'Griefing test' in page.locator('.ban-table').inner_text() and 'Server' in page.locator('.ban-table').inner_text(), page.locator('.ban-table').inner_text()[:220])
    check('Banned player disappears from online list', wait(lambda: page.locator('.player-item:has-text("Steve")').count()==0, 15))
    page.screenshot(path='shots/41-players-banned-dark.png')
    page.locator('.ban-table tbody tr:has-text("Steve") button:has-text("Unban")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.click('.dialog button:has-text("Unban player")')
    check('Unban removes Steve from banned list', wait(lambda: page.locator('.ban-table tbody tr:has-text("Steve")').count()==0, 15))
    # reconnect Steve for later screenshots/tests
    subprocess.Popen([shutil.which('node') or 'node', 'bot.js', 'Steve'], cwd=TMP+r'\bot', stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x00000008|0x00000200)

    # ---- Performance page
    page.click('button.nav-item:has-text("Performance")'); page.wait_for_url('**/performance**'); page.wait_for_selector('text=Performance timeline', timeout=10000); time.sleep(1.2)
    check('Performance page renders real ECharts canvas', page.locator('.chart canvas').count()>=1)
    check('Performance page honest about unavailable TPS/MSPT/GC', page.locator('text=Not reported').count()>0 and page.locator('text=Not collected').count()>0)
    check('Performance page shows real host snapshot', page.locator('text=Host CPU').count()==1 and page.locator('text=Host memory').count()==1)
    page.click('.range-tab:has-text("15m")'); page.wait_for_url('**/performance?range=15m', timeout=5000); time.sleep(1.2)
    check('Performance range switch updates URL and stays usable', page.locator('.range-tab.active:has-text("15m")').count()==1 and page.locator('.chart canvas').count()>=1)
    page.screenshot(path='shots/42-performance-dark.png')
    # correlated warning/error section exists
    check('Performance shows warnings/errors section with honest scope', page.locator('text=Recent warnings and errors').count()==1 and page.locator('.event-list').count()>=0)

    # ---- Backups page
    page.click('button.nav-item:has-text("Backups")'); page.wait_for_url('**/backups**'); page.wait_for_selector('.policy', timeout=10000); time.sleep(.8)
    pol_title=page.locator('.policy h2').first.inner_text()
    check('Backups page lists real Crafty policy', 'Default Backup' in pol_title, pol_title)
    check('Backups page lists real existing archives', page.locator('.backup-table tbody tr').count()>=1 and page.locator('.archive-name').first.inner_text().endswith('.zip'), page.locator('.archive-name').first.inner_text())
    page.screenshot(path='shots/43-backups-empty-dark.png')
    # palette backup now opens confirm from palette; cancel first
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette'); page.locator('.palette-search input').fill('backup now'); time.sleep(.4)
    first=page.locator('.palette-row').first.inner_text()
    check('Palette backup now is wired to Backups API', 'Run backup now' in first and 'confirm' in first, first)
    page.keyboard.press('Enter'); page.wait_for_selector('.dialog', timeout=6000); time.sleep(.3)
    check('Palette backup now opens policy confirmation', 'Run Default Backup?' in page.locator('.dialog').inner_text() and 'Survival' in page.locator('.dialog').inner_text(), page.locator('.dialog').inner_text()[:120])
    page.click('.dialog button:has-text("Cancel")'); time.sleep(.3)

    # run real backup via UI
    before_rows=page.locator('.backup-table tbody tr').count()
    page.click('.policy button:has-text("Run backup")'); page.wait_for_selector('.dialog'); time.sleep(.3)
    page.click('.dialog button:has-text("Run backup")')
    page.wait_for_selector('.banner.info:has-text("Backup in progress")', timeout=6000)
    check('Backup run shows progress banner', True)
    ok=wait(lambda: page.locator('.backup-table tbody tr').count()>before_rows, 50)
    check('Real Crafty backup archive appears in table', ok, page.locator('.backup-table').inner_text()[:180] if page.locator('.backup-table').count() else 'no table')
    wait(lambda: page.locator('.toast:has-text("Backup created")').count()>0, 15)
    time.sleep(.5)
    archive=page.locator('.archive-name').first.inner_text()
    check('Archive filename is a timestamped zip', archive.endswith('.zip') and len(archive)>=19, archive)
    page.screenshot(path='shots/44-backups-archive-dark.png')
    # download real archive via preserved backend route
    bdata=s.get(base+f'/api/v3/mallard/servers/{SID}/backups').json()['data']; policy=bdata['policies'][0]
    dl=s.get(base+f"/api/v2/servers/{SID}/backups/backup/{policy['id']}/download/{archive}")
    check('Archive downloads through Crafty backup route', dl.status_code==200 and len(dl.content)>1000, (dl.status_code, len(dl.content)))
    # Overview reflects real latest backup
    page.click('.sidebar button.nav-item:has-text("Overview")'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(2)
    check('Overview latest backup reflects real archive', page.locator('.metric:has-text("Latest backup")').inner_text().find(archive[:10])>=0 or 'Complete' in page.locator('.metric:has-text("Latest backup")').inner_text() or archive in page.locator('.metric:has-text("Latest backup")').inner_text(), page.locator('.metric:has-text("Latest backup")').inner_text())
    check('Overview no longer shows no-backup alert', page.locator('.alert-row:has-text("No completed backup")').count()==0)

    # restore: stop server, restore archive via UI, start again
    page.click('.head-actions button:has-text("Stop")'); page.wait_for_selector('.dialog'); time.sleep(.3); page.click('.dialog button:has-text("Stop server")')
    page.wait_for_selector('.head-actions button:has-text("Start server")', timeout=20000)
    page.click('button.nav-item:has-text("Backups")'); page.wait_for_url('**/backups**'); page.wait_for_selector('.backup-table tbody tr', timeout=10000); time.sleep(.6)
    restore_btn=page.locator('.backup-table button:has-text("Restore")').first
    check('Restore button enabled when server is stopped', not restore_btn.is_disabled())
    restore_btn.click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    dlg=page.locator('.dialog').inner_text()
    check('Restore confirmation warns about replacing server directory', 'Restore ' in dlg and 'server directory will be replaced' in dlg and 'Survival' in dlg, dlg[:150])
    page.screenshot(path='shots/45-restore-confirm-dark.png')
    page.click('.dialog button:has-text("Restore archive")')
    page.wait_for_selector('.banner.warn:has-text("Restore queued")', timeout=6000)
    time.sleep(12)
    srv_dir=os.path.join(TMP,'crafty','servers',SID)
    check('Restore restored server files on disk (server.jar, world, eula)', all(os.path.exists(os.path.join(srv_dir, f)) for f in ['server.jar','world','eula.txt','server.properties']), os.listdir(srv_dir)[:12])
    # start server again via UI
    page.click('.sidebar button.nav-item:has-text("Overview")'); page.wait_for_url('**/overview**'); page.wait_for_selector('.head-actions button:has-text("Start server")', timeout=10000)
    page.click('.head-actions button:has-text("Start server")')
    check('Server starts successfully after restore', wait(lambda: page.locator('.head-actions button:has-text("Stop")').count()==1, 35000))
    time.sleep(2)
    page.screenshot(path='shots/46-overview-after-restore-dark.png')
    check('no page errors during parity test', len(errs)==0, errs[:4])
    ctx.close()

    # ---- viewer / operator role isolation on new endpoints
    for user,pw,label in [('viewer','ViewerPass!123','viewer'),('operator','OperatorPass!123','operator')]:
        rs=requests.Session(); rs.verify=False; rs.post(base+'/api/v2/auth/login/', json={'username':user,'password':pw})
        r=rs.get(base+f'/api/v3/mallard/servers/{SID}/players')
        d=r.json().get('data',{})
        check(f'{label} players read: online visible, banned hidden by permission', r.status_code==200 and 'banned' in d and d['banned']==[] and not d['permissions']['players'], (r.status_code, d.get('banned'), d.get('permissions',{}).get('players')))
        r=rs.post(base+f'/api/v3/mallard/servers/{SID}/players/action', json={'action':'kick','player':'Alex'})
        check(f'{label} moderation action rejected 403', r.status_code==403, (r.status_code, r.text[:70]))
        r=rs.get(base+f'/api/v3/mallard/servers/{SID}/backups')
        expected=200 if label=='operator' else 403
        # operator role was created with Commands+Terminal+Logs only, so Backup is denied too
        check(f'{label} backups endpoint denied 403 (no Backup permission)', r.status_code==403, (r.status_code, r.text[:70]))
        r=rs.post(base+f'/api/v3/mallard/servers/{SID}/backups/eb5758e7-05fa-48c9-869f-871658477379/run')
        check(f'{label} backup run rejected 403', r.status_code==403, r.status_code)
        rs.close()
    browser.close()

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
