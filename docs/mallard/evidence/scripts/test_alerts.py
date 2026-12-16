import json, time, requests, urllib3, sqlite3, threading, os
from http.server import BaseHTTPRequestHandler, HTTPServer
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
hook_payloads=[]
class HookHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            ln=int(self.headers.get('Content-Length') or 0)
            hook_payloads.append(json.loads(self.rfile.read(ln).decode('utf-8')))
        except Exception:
            hook_payloads.append({'bad':'payload'})
        self.send_response(204); self.end_headers()
    def log_message(self,*a): pass
hook_server=HTTPServer(('127.0.0.1',0), HookHandler)
hook_port=hook_server.server_address[1]
hook_url=f'http://127.0.0.1:{hook_port}/hook'
threading.Thread(target=hook_server.serve_forever, daemon=True).start()

s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
SID_PATH=f'/api/v3/mallard/servers/{SID}'
# ensure server running so samples are meaningful
if not s.get(base+SID_PATH+'/overview?range=15m').json()['data']['stats']['running']:
    s.post(base+SID_PATH+'/actions/start_server/')
    wait(lambda: s.get(base+SID_PATH+'/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
time.sleep(2)

# permissions
r=requests.get(base+'/api/v3/mallard/alerts/settings', verify=False); check('unauth alerts settings rejected 403', r.status_code==403, r.status_code)
r=v.get(base+'/api/v3/mallard/alerts/settings'); check('viewer alerts settings rejected 403', r.status_code==403, r.status_code)
r=v.patch(base+'/api/v3/mallard/alerts/settings', json={'retention_days':5}); check('viewer alerts settings PATCH rejected 403', r.status_code==403, r.status_code)
r=v.post(base+'/api/v3/mallard/alerts/collect'); check('viewer manual collect rejected 403', r.status_code==403, r.status_code)
r=v.get(base+f'/api/v3/mallard/alerts?server_id={SID}'); check('viewer can read alerts for own server', r.status_code==200 and 'rules' in r.json()['data'], r.status_code)
r=requests.get(base+SID_PATH+'/history?range=15m', verify=False); check('unauth history rejected 403', r.status_code==403, r.status_code)
r=v.get(base+SID_PATH+'/history?range=15m'); check('viewer can read retained history for own server', r.status_code==200, r.status_code)

# validation
for bad, name in [
    ({'bogus':1}, 'unknown settings field rejected 400'),
    ({'retention_days':0}, 'retention 0 rejected 400'),
    ({'retention_days':91}, 'retention 91 rejected 400'),
    ({'sample_interval_seconds':1}, 'sample interval 1 rejected 400'),
    ({'sample_interval_seconds':301}, 'sample interval 301 rejected 400'),
    ({'discord_webhook_url':'ftp://example.com/x'}, 'non-http webhook rejected 400'),
    ({'rules':{'nope':{'enabled':True}}}, 'unknown rule rejected 400'),
    ({'rules':{'high_cpu':{'threshold':0}}}, 'high_cpu threshold 0 rejected 400'),
    ({'rules':{'low_disk':{'threshold':101}}}, 'low_disk threshold 101 rejected 400'),
    ({'rules':{'high_cpu':{'duration_seconds':-1}}}, 'negative duration rejected 400'),
    ({'rules':{'server_unavailable':{'threshold':5}}}, 'server_unavailable numeric threshold rejected 400'),
]:
    r=s.patch(base+'/api/v3/mallard/alerts/settings', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:110]))
r=s.get(base+SID_PATH+'/history?range=2y'); check('invalid history range rejected 400', r.status_code==400, r.status_code)
r=s.get(base+SID_PATH+'/history?range=custom&from=500&to=100'); check('invalid custom history range rejected 400', r.status_code==400, r.status_code)

# configure test: retention 7, sample 30, discord stub, rules mostly disabled, low_disk active
r=s.patch(base+'/api/v3/mallard/alerts/settings', json={'retention_days':7,'sample_interval_seconds':30,'discord_enabled':True,'discord_webhook_url':hook_url})
check('retention and discord settings saved', r.status_code==200, (r.status_code, r.text[:120]))
cfg=r.json()['data']
check('settings response masks discord URL and never returns secret URL', cfg['config']['discord_webhook_url_masked']==f'http://127.0.0.1:{hook_port}/…' and hook_url not in r.text and cfg['config']['has_discord_webhook'] is True, cfg['config']['discord_webhook_url_masked'])
rules_patch={'server_unavailable':{'enabled':False},'high_cpu':{'enabled':False},'high_memory':{'enabled':False},'slow_ticks':{'enabled':False},'low_disk':{'enabled':True,'threshold':99.9,'duration_seconds':0,'cooldown_seconds':1,'recovery_message':'Disk space recovered in test'}}
r=s.patch(base+'/api/v3/mallard/alerts/settings', json={'rules':rules_patch}); check('alert rules patched', r.status_code==200 and r.json()['data']['config']['rules']['low_disk']['threshold']==99.9, (r.status_code, r.text[:120]))

# stub Discord test endpoint
r=s.post(base+'/api/v3/mallard/alerts/test-discord'); check('Discord test endpoint sends to stub webhook', r.status_code==200 and any('Mallard test alert' in p.get('content','') for p in hook_payloads), (r.status_code, r.text[:100], len(hook_payloads)))

# force retention prune check: inject old host sample then collect
db_file=os.path.join(TMP,'crafty','app','config','db','mallard_metrics.sqlite')
conn=sqlite3.connect(db_file); old_ts=int(time.time())-9*86400; conn.execute('INSERT OR REPLACE INTO host_samples(ts,cpu,mem_percent,disk_free_percent,disk_free_bytes) VALUES(?,?,?,?,?)',(old_ts,1.0,1.0,1.0,1)); conn.commit(); conn.close()
before=len(hook_payloads)
r=s.post(base+'/api/v3/mallard/alerts/collect'); got=r.json()['data']; check('manual collect writes samples, fires low_disk and reports prune counters', r.status_code==200 and got['samples_written']>=1 and 'host_deleted' in got['pruned'] and any(a['rule_id']=='low_disk' for a in got['active']), got)
check('firing alert delivered to Discord stub', wait(lambda: len(hook_payloads)>before and '[ALERT]' in hook_payloads[-1].get('content',''), 5), hook_payloads[-1:] if hook_payloads else None)
conn=sqlite3.connect(db_file); old_left=conn.execute('SELECT COUNT(*) FROM host_samples WHERE ts=?',(old_ts,)).fetchone()[0]; conn.close()
check('old sample physically pruned from metrics DB', old_left==0, old_left)
alerts=s.get(base+f'/api/v3/mallard/alerts?server_id={SID}').json()['data']
check('alerts API shows active low_disk and firing event with Discord sent', any(a['rule_id']=='low_disk' for a in alerts['active']) and alerts['events'] and alerts['events'][0]['kind']=='firing' and alerts['events'][0]['discord_status']=='sent', alerts['events'][:1])
# cooldown repeat
time.sleep(1.2); r=s.post(base+'/api/v3/mallard/alerts/collect'); ev=s.get(base+f'/api/v3/mallard/alerts?server_id={SID}').json()['data']['events'][0]
check('cooldown elapsed emits reminder event', ev['kind']=='firing' and 'reminder; still active' in ev['message'], ev['message'])
# retained history API
hist=s.get(base+SID_PATH+'/history?range=15m').json()['data']
check('retained history returns downsample points with fields', hist['samples']>=1 and len(hist['points'])>=1 and all(k in hist['points'][0] for k in ['t','cpu','mem_percent','online','running','ts']) and hist['source']=='mallard-retention', hist['points'][:1])
now=int(time.time()); ch=s.get(base+SID_PATH+f'/history?range=custom&from={now-600}&to={now+120}').json()['data']
check('custom history range returns buckets', ch['samples']>=1 and len(ch['points'])>=1, ch['samples'])

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    ov=page.locator('.page').inner_text()
    check('Overview shows backend active alert with message', 'Alert · Low host disk space' in ov and 'Host disk free space' in ov, ov[:220])
    page.screenshot(path='shots/150-overview-alert-dark.png')
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=Retention & alerts', timeout=8000); time.sleep(.3)
    page.click('button.admin-row:has-text("Retention & alerts")'); page.wait_for_url('**/settings/alerts**'); page.wait_for_selector('h1:has-text("Retention & alerts")', timeout=8000); time.sleep(.8)
    txt=page.locator('.page').inner_text(); html=page.content()
    check('Alerts page shows active low_disk alert, stats and event timeline', 'Low host disk space' in txt and 'Host disk free space' in txt and 'Active alerts' in txt and 'Test Phone' not in txt and 'firing' in txt and 'sent' in txt and 'Collector' in txt, txt[:220])
    check('Alerts page masks Discord webhook and never embeds secret URL', f'http://127.0.0.1:{hook_port}/…' in txt and hook_url not in txt and hook_url not in html and page.locator('input[type=password]').input_value()=='')
    check('Rules list includes all six rules with low_tps and slow_ticks honest unavailable notes', page.locator('.rule-card').count()==6 and 'Waits for TPS/MSPT telemetry' in txt and 'Waits for Paper TPS telemetry' in txt and 'Game unavailable' in txt and 'High process CPU' in txt and 'Low host disk space' in txt and 'Low TPS' in txt)
    page.screenshot(path='shots/151-alerts-active-dark.png')
    # collect now UI
    before_samples=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['stats']['host_samples']
    page.click('button:has-text("Collect sample now")'); page.wait_for_selector('.toast:has-text("Metrics sample collected")', timeout=8000); time.sleep(.6)
    after_samples=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['stats']['host_samples']
    check('Collect sample now button adds a sample', after_samples>before_samples, (before_samples, after_samples))
    # retention form save
    nums=page.locator('.policy-form input[type=number]')
    nums.nth(0).fill('8'); nums.nth(1).fill('31')
    page.click('.policy-form button:has-text("Save retention")'); page.wait_for_selector('.toast:has-text("Retention policy saved")', timeout=8000); time.sleep(.6)
    cfgnow=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['config']
    check('Retention form persists days and interval', cfgnow['retention_days']==8 and cfgnow['sample_interval_seconds']==31, (cfgnow['retention_days'], cfgnow['sample_interval_seconds']))
    # rules UI save
    card=page.locator('.rule-card:has-text("High process CPU")')
    card.locator('input[type=checkbox]').check()
    card.locator('input[type=number]').nth(0).fill('80')
    card.locator('input[type=text]').fill('CPU recovered via UI')
    card.locator('button:has-text("Save rule")').click(); page.wait_for_selector('.toast:has-text("High process CPU rule saved")', timeout=8000); time.sleep(.6)
    r80=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['config']['rules']['high_cpu']
    check('Rule card saves threshold and recovery message', r80['enabled'] is True and r80['threshold']==80.0 and r80['recovery_message']=='CPU recovered via UI', r80)
    page.screenshot(path='shots/152-alerts-rules-dark.png')
    # Discord test + clear + re-set through UI
    before_test=len(hook_payloads)
    page.click('button:has-text("Send test alert")'); page.wait_for_selector('.toast:has-text("Test notification sent")', timeout=8000); time.sleep(.4)
    check('UI Discord test hits stub webhook', len(hook_payloads)>before_test and 'Mallard test alert' in hook_payloads[-1].get('content',''), hook_payloads[-1:])
    page.click('button:has-text("Clear webhook")'); page.wait_for_selector('.toast:has-text("Discord webhook cleared")', timeout=8000); time.sleep(.6)
    c1=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['config']
    check('Clear webhook removes stored URL and mask', c1['has_discord_webhook'] is False and c1['discord_webhook_url_masked']=='', c1)
    page.locator('input[type=password]').fill(hook_url)
    if not page.locator('.discord-form .check-row input').is_checked(): page.locator('.discord-form .check-row input').check()
    page.click('button:has-text("Save Discord")'); page.wait_for_selector('.toast:has-text("Discord notification settings saved")', timeout=8000); time.sleep(.7)
    html2=page.content(); txt2=page.locator('.page').inner_text()
    c2=s.get(base+'/api/v3/mallard/alerts/settings').json()['data']['config']
    check('UI saves replacement webhook while staying masked and absent from DOM', c2['has_discord_webhook'] is True and c2['discord_enabled'] is True and hook_url not in html2 and f'http://127.0.0.1:{hook_port}/…' in txt2)
    # resolve via API and check UI event timeline
    s.patch(base+'/api/v3/mallard/alerts/settings', json={'rules':{'low_disk':{'threshold':0.1}}})
    before_res=len(hook_payloads)
    r=s.post(base+'/api/v3/mallard/alerts/collect'); time.sleep(.4)
    check('resolved event sent to Discord stub with recovery message', wait(lambda: len(hook_payloads)>before_res and any('[RESOLVED]' in p.get('content','') and 'Disk space recovered in test' in p.get('content','') for p in hook_payloads[before_res:]), 5), hook_payloads[before_res:][-1:])
    al=s.get(base+f'/api/v3/mallard/alerts?server_id={SID}').json()['data']
    check('resolved event recorded and active alert cleared', not any(a['rule_id']=='low_disk' for a in al['active']) and any(e['kind']=='resolved' and 'Disk space recovered in test' in e['message'] for e in al['events']), al['events'][:2])
    page.reload(wait_until='networkidle'); page.wait_for_selector('h1:has-text("Retention & alerts")', timeout=8000); time.sleep(.6)
    txt3=page.locator('.page').inner_text()
    check('UI event timeline shows resolved entry and no active alert card', 'resolved' in txt3 and 'Disk space recovered in test' in txt3 and 'Active alerts' not in txt3, txt3[:220])
    # performance retained history
    page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.retained-section', timeout=8000); time.sleep(1)
    rtxt=page.locator('.retained-section').inner_text()
    check('Performance retained history section renders real buckets', 'Retained history · Mallard store' in rtxt and page.locator('.retained-section .range-tab').count()==6 and ('buckets from' in rtxt or 'No retained samples' in rtxt))
    page.locator('.retained-section .range-tab:has-text("7d")').click(); time.sleep(1)
    rtxt7=page.locator('.retained-section').inner_text()
    check('Retained history 7d range requests bucket 3600s', 'bucket 3600s' in rtxt7 or 'No retained samples' in rtxt7, rtxt7[:180])
    page.screenshot(path='shots/153-performance-retained-history-dark.png')
    # mobile alerts
    page.set_viewport_size({'width':390,'height':844}); page.goto(base+'/mallard/settings/alerts', wait_until='networkidle'); page.wait_for_selector('h1:has-text("Retention & alerts")', timeout=8000); time.sleep(.5)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Alerts no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/154-mobile-alerts-dark.png')
    page.set_viewport_size({'width':1440,'height':900})
    # viewer denied
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+'/mallard/settings/alerts', wait_until='networkidle'); vp.wait_for_selector('text=Superuser access required', timeout=8000)
    check('Non-superuser sees denied state on Retention & alerts page', vp.locator('h2:has-text("Superuser access required")').count()==1)
    check('no page errors in alerts test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()

# reset default configuration
defaults={'retention_days':30,'sample_interval_seconds':30,'discord_enabled':False,'discord_webhook_url':'','rules':{
    'server_unavailable':{'enabled':True,'threshold':None,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Server is running again.'},
    'high_cpu':{'enabled':True,'threshold':85.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Process CPU returned below the threshold.'},
    'high_memory':{'enabled':True,'threshold':90.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Process memory returned below the threshold.'},
    'low_disk':{'enabled':True,'threshold':10.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Host disk free space recovered above the threshold.'},
    'slow_ticks':{'enabled':False,'threshold':50.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Tick duration recovered below the threshold.'},
}}
r=s.patch(base+'/api/v3/mallard/alerts/settings', json=defaults); check('configuration reset to defaults', r.status_code==200 and r.json()['data']['config']['retention_days']==30, (r.status_code, r.text[:100]))
hook_server.shutdown()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
