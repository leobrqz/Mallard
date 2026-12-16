import json, time, requests, urllib3, socket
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
S=f'/api/v3/mallard/servers/{SID}'
# ensure server running and bridge plugin serving
ov=s.get(base+S+'/overview?range=15m').json()['data']
if not ov['stats']['running']:
    s.post(base+S+'/actions/start_server/')
    wait(lambda: s.get(base+S+'/overview?range=15m').json()['data']['stats']['running'] is True, 50, 0.8)
def port_open():
    try:
        sk=socket.socket(); sk.settimeout(0.4); ok=sk.connect_ex(('127.0.0.1',25577))==0; sk.close(); return ok
    except Exception: return False
wait(port_open, 45, 0.5); time.sleep(4)
wait(lambda: requests.get('http://127.0.0.1:8765/health', headers={'Authorization':'Bearer live-test-token'}, timeout=1).status_code==200, 25, 0.5)
# Enable slow_ticks just below the live MSPT reading so it fires immediately
live_mspt = s.get(base+S+'/telemetry').json()['data']['telemetry'].get('mspt') or 1.0
slow_threshold = max(0.05, round(float(live_mspt) * 0.75, 2))
resolve_threshold = min(10000.0, round(float(live_mspt) + 25.0, 2))
r=s.patch(base+'/api/v3/mallard/alerts/settings', json={'rules':{'slow_ticks':{'enabled':True,'threshold':slow_threshold,'duration_seconds':0,'cooldown_seconds':0,'recovery_message':'Ticks recovered in test'}}})
check('slow_ticks rule enabled for telemetry test', r.status_code==200 and r.json()['data']['config']['rules']['slow_ticks']['enabled'] is True, (r.status_code, r.text[:120]))
r=s.post(base+'/api/v3/mallard/alerts/collect'); got=r.json().get('data',{})
check('collector stores real bridge TPS/MSPT and fires slow_ticks alert', r.status_code==200 and any(a['rule_id']=='slow_ticks' for a in got.get('active',[])), got.get('active'))
alerts=s.get(base+f'/api/v3/mallard/alerts?server_id={SID}').json()['data']
sl=[a for a in alerts['active'] if a['rule_id']=='slow_ticks']
check('active slow_ticks alert reports real mspt value and message', sl and sl[0]['value'] is not None and sl[0]['value']<1000 and 'mspt' in sl[0]['message'], sl[:1])
# history now includes tps/mspt series
hist=s.get(base+S+'/history?range=15m').json()['data']
pts=[p for p in hist['points'] if p.get('tps') is not None and p.get('mspt') is not None]
check('retained history includes real TPS/MSPT samples from bridge telemetry', len(pts)>=1 and pts[-1]['tps']<=20 and pts[-1]['tps']>=0 and pts[-1]['mspt']>=0, pts[-1] if pts else hist['points'][-1:])
# resolve by raising threshold above current mspt
r=s.patch(base+'/api/v3/mallard/alerts/settings', json={'rules':{'slow_ticks':{'threshold':resolve_threshold}}})
r=s.post(base+'/api/v3/mallard/alerts/collect'); alerts2=s.get(base+f'/api/v3/mallard/alerts?server_id={SID}').json()['data']
check('slow_ticks resolves when threshold is above real mspt', r.status_code==200 and not any(a['rule_id']=='slow_ticks' for a in alerts2['active']) and any(e['rule_id']=='slow_ticks' and e['kind']=='resolved' and 'Ticks recovered in test' in e['message'] for e in alerts2['events']), alerts2['events'][:2])
# UI check alerts page shows slow ticks rule note updated and no active; Performance retained history still works
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.goto(base+'/mallard/settings/alerts', wait_until='networkidle'); page.wait_for_selector('h1:has-text("Retention & alerts")', timeout=10000); time.sleep(.7)
    txt=page.locator('.page').inner_text()
    check('Alerts UI explains slow_ticks uses live telemetry and shows resolved event', 'applies the threshold once live Paper telemetry reports MSPT' in txt and 'Ticks recovered in test' in txt and 'resolved' in txt, txt[:220])
    page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.retained-section', timeout=10000); time.sleep(1.0)
    page.locator('.retained-section .range-tab:has-text("15m")').click(); time.sleep(.8)
    rtxt=page.locator('.retained-section').inner_text()
    check('Performance retained history renders buckets with new telemetry samples', 'buckets from' in rtxt or 'No retained samples' not in rtxt, rtxt[:160])
    check('no page errors in telemetry alerts test', len(errs)==0, errs[:3])
    c.close(); b.close()
# reset defaults
defaults={'retention_days':30,'sample_interval_seconds':30,'discord_enabled':False,'discord_webhook_url':'','rules':{
    'server_unavailable':{'enabled':True,'threshold':None,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Server is running again.'},
    'high_cpu':{'enabled':True,'threshold':85.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Process CPU returned below the threshold.'},
    'high_memory':{'enabled':True,'threshold':90.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Process memory returned below the threshold.'},
    'low_disk':{'enabled':True,'threshold':10.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Host disk free space recovered above the threshold.'},
    'slow_ticks':{'enabled':False,'threshold':50.0,'duration_seconds':60,'cooldown_seconds':300,'recovery_message':'Tick duration recovered below the threshold.'},
}}
r=s.patch(base+'/api/v3/mallard/alerts/settings', json=defaults); check('alert configuration reset to defaults', r.status_code==200 and r.json()['data']['config']['rules']['slow_ticks']['enabled'] is False)
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
