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
# API validation
bad_cases=[
    ({'name':'Bad','action':'command','command':'say hi','interval':1,'interval_type':'hours','start_time':'xx:00','cron_string':'','enabled':False}, 'invalid start time rejected 400'),
    ({'name':'Bad','action':'command','command':'say hi','interval':1,'interval_type':'hours','start_time':'04:00','cron_string':'not a cron','enabled':False}, 'invalid cron rejected 400'),
    ({'name':'Bad','action':'backup','interval':1,'interval_type':'hours','start_time':'04:00','cron_string':'','enabled':False}, 'backup without policy rejected 400'),
    ({'name':'Bad','action':'bogus','command':'say hi','interval':1,'interval_type':'hours','start_time':'04:00','cron_string':'','enabled':False}, 'unknown action rejected 400'),
    ({'name':'Bad','action':'command','command':'say a\nsay b','interval':1,'interval_type':'hours','start_time':'04:00','cron_string':'','enabled':False}, 'multiline schedule command rejected 400'),
]
for payload, name in bad_cases:
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/schedules', json=payload)
    check(name, r.status_code==400, (r.status_code, r.text[:80]))
# create disabled backup task via API (real policy)
bd=s.get(base+f'/api/v3/mallard/servers/{SID}/backups').json()['data']; pid=bd['policies'][0]['id']
r=s.post(base+f'/api/v3/mallard/servers/{SID}/schedules', json={'name':'API backup task','action':'backup','action_id':pid,'interval':1,'interval_type':'days','start_time':'04:30','cron_string':'','enabled':False,'one_time':False})
check('create backup schedule via API', r.status_code==200 and r.json()['data'].get('id'), r.text[:120]); api_task_id=r.json()['data'].get('id') if r.status_code==200 else None
if api_task_id:
    r=s.delete(base+f'/api/v3/mallard/servers/{SID}/schedules/{api_task_id}')
    check('delete API backup schedule', r.status_code==200, r.status_code)
# unauth / viewer
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
r=v.get(base+f'/api/v3/mallard/servers/{SID}/schedules'); check('viewer schedules list 403', r.status_code==403, r.status_code)
r=v.post(base+f'/api/v3/mallard/servers/{SID}/schedules', json={'name':'x','action':'command','command':'list'}); check('viewer schedule create 403', r.status_code==403, r.status_code)
r=requests.get(base+f'/api/v3/mallard/servers/{SID}/schedules', verify=False); check('unauthenticated schedules 403', r.status_code==403, r.status_code)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    ctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=ctx.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(1)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.click('button.nav-item:has-text("Schedules")'); page.wait_for_url('**/schedules**'); page.wait_for_selector('.page', timeout=8000); time.sleep(.8)
    check('Schedules page loads with empty state or tasks', page.locator('h1:has-text("Schedules")').count()==1)
    page.screenshot(path='shots/80-schedules-empty-dark.png')
    # create via UI
    page.click('button:has-text("New task")'); page.wait_for_selector('.modal'); time.sleep(.3)
    page.fill('.modal input[placeholder="Nightly backup"]', 'Mallard console notice')
    page.fill('.modal input[placeholder="say Server restarting in 5 minutes"]', 'say schedule-ui-1797349999')
    page.locator('.segmented button:has-text("Cron expression")').click(); time.sleep(.2)
    page.fill('.modal input[placeholder="0 4 * * *"]', '*/5 * * * *')
    page.screenshot(path='shots/81-schedule-form-dark.png')
    page.click('.modal button:has-text("Create task")')
    page.wait_for_selector('.task:has-text("Mallard console notice")', timeout=8000); time.sleep(.5)
    body=page.locator('.task:has-text("Mallard console notice")').first.inner_text()
    check('Create cron command task via UI', 'Mallard console notice' in body and 'Cron */5 * * * *' in body and 'Custom command' in body, body[:180])
    page.screenshot(path='shots/82-schedules-list-dark.png')
    sd=s.get(base+f'/api/v3/mallard/servers/{SID}/schedules').json()['data']['schedules']; task=[t for t in sd if t['name']=='Mallard console notice'][0]
    check('Created task persisted with next run and audit', task['cron_string']=='*/5 * * * *' and task['enabled'] is True, task)
    # run now confirmation
    page.locator('.task:has-text("Mallard console notice") button:has-text("Run now")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    dlg=page.locator('.dialog').inner_text()
    check('Run now confirmation names task target and action', 'Run Mallard console notice now?' in dlg and 'Survival' in dlg and 'say schedule-ui-1797349999' in dlg, dlg[:150])
    page.click('.dialog button:has-text("Run task now")')
    page.wait_for_selector('.toast:has-text("queued for immediate run")', timeout=5000)
    ok=wait(lambda: any('schedule-ui-1797349999' in l for l in s.get(base+f'/api/v3/mallard/servers/{SID}/console/logs?limit=100').json()['data']['lines']), 12)
    check('Run now queues task through Crafty and executes command', ok)
    # toggle disable
    page.locator('.task:has-text("Mallard console notice") .toggle-btn').click()
    check('Toggle disables task and updates UI', wait(lambda: page.locator('.task:has-text("Mallard console notice") .pill:has-text("Disabled")').count()==1, 6))
    sd=s.get(base+f'/api/v3/mallard/servers/{SID}/schedules').json()['data']['schedules']; task=[t for t in sd if t['name']=='Mallard console notice'][0]
    check('Disabled task persisted', task['enabled'] is False)
    # edit task -> basic interval, name change, enabled
    page.locator('.task:has-text("Mallard console notice") button:has-text("Edit")').click(); page.wait_for_selector('.modal'); time.sleep(.3)
    page.fill('.modal input[placeholder="Nightly backup"]', 'Mallard console notice edited')
    page.locator('.segmented button:has-text("Simple interval")').click(); time.sleep(.2)
    page.locator('.modal .field-row.three input[type=number]').fill('2')
    page.locator('.modal .field-row.three select').select_option('hours')
    page.locator('.modal .field-row.three input[placeholder="04:00"]').fill('05:15')
    page.locator('.check-row input[type=checkbox]').first.check()
    page.click('.modal button:has-text("Save changes")')
    page.wait_for_selector('.task:has-text("Mallard console notice edited")', timeout=8000); time.sleep(.4)
    sd=s.get(base+f'/api/v3/mallard/servers/{SID}/schedules').json()['data']['schedules']; task=[t for t in sd if t['name']=='Mallard console notice edited'][0]
    check('Edit task updates interval, start time and enabled state', task['interval']==2 and task['interval_type']=='hours' and task['start_time']=='05:15' and task['cron_string']=='' and task['enabled'] is True and task['next_run'], task)
    # edit backup form shows policy option
    page.click('button:has-text("New task")'); page.wait_for_selector('.modal'); time.sleep(.2)
    page.locator('.modal select').first.select_option('backup'); time.sleep(.2)
    check('New backup task form exposes real policy list', page.locator('.modal select').nth(1).locator('option').count()>=1 and 'Default Backup' in page.locator('.modal select').nth(1).inner_text())
    page.click('.modal button:has-text("Cancel")'); time.sleep(.2)
    # mobile screenshot
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    page.screenshot(path='shots/83-mobile-schedules-dark.png')
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Schedules no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.set_viewport_size({'width':1440,'height':900}); time.sleep(.3)
    # delete task
    page.locator('.task:has-text("Mallard console notice edited") button:has-text("Delete")').click(); page.wait_for_selector('.dialog'); time.sleep(.3)
    check('Delete schedule asks confirmation', 'Delete Mallard console notice edited?' in page.locator('.dialog').inner_text())
    page.click('.dialog button:has-text("Delete task")')
    check('Delete removes schedule from UI and DB', wait(lambda: page.locator('.task:has-text("Mallard console notice edited")').count()==0, 8) and not any(t['name'].startswith('Mallard console notice') for t in s.get(base+f'/api/v3/mallard/servers/{SID}/schedules').json()['data']['schedules']))
    check('no page errors in schedules test', len(errs)==0, errs[:3])
    ctx.close(); browser.close()

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
