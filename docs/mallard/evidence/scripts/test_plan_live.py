import json, time, requests, urllib3, socket, os, subprocess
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
S=f'/api/v3/mallard/servers/{SID}'
# ensure server running and Plan webserver ready
ov=s.get(base+S+'/overview?range=15m').json()['data']
if not ov['stats']['running']:
    s.post(base+S+'/actions/start_server/')
    wait(lambda: s.get(base+S+'/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
def plan_api_ready():
    try:
        return requests.get('http://127.0.0.1:8804/v1/players', timeout=1).status_code==200
    except Exception:
        return False
wait(plan_api_ready, 40, 0.8)
# ensure Plan has an Alex session from earlier; join bot briefly if missing
raw=requests.get('http://127.0.0.1:8804/v1/sessions', timeout=3).json()
if not any(x.get('playerName')=='Alex' for x in raw if isinstance(x,dict)):
    p=subprocess.Popen(['node','bot.js','Alex'], cwd=os.path.join(TMP,'bot'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(5); p.terminate(); time.sleep(2)
r=requests.get(base+S+'/plan', verify=False); check('unauth plan API rejected 403', r.status_code==403, r.status_code)
r=v.get(base+S+'/plan'); vd=r.json().get('data') or {}; check('viewer reads Plan analytics read-only with real data', r.status_code==200 and vd.get('available') is True and vd.get('detected') is True and len(vd.get('players',[]))>=1, (r.status_code, vd.get('reason')))
r=s.get(base+S+'/plan'); pd=r.json().get('data',{})
al=[x for x in pd.get('players',[]) if x['name']=='Alex']
check('Plan adapter returns real player historical statistics', pd.get('available') is True and al and al[0]['playtime_seconds']>=5 and (al[0]['sessions'] or 0)>=1 and al[0]['last_seen'] and al[0]['registered_at'] and pd.get('server_uuid'), al[0] if al else pd.get('players',[])[:2])
se=[x for x in pd.get('sessions',[]) if x['player']=='Alex']
check('Plan adapter returns real recent sessions without join IPs', se and se[0]['duration_seconds']>=5 and 'world' in se[0]['world'] and se[0]['server_name'] and 'joinAddress' not in json.dumps(pd['sessions']), se[:1])
check('Plan source URL is loopback and masked/credential-free', pd.get('source_url','').startswith('http://127.0.0.1:8804') or pd.get('source_url','').startswith('http://localhost:8804'), pd.get('source_url'))
integ=s.get(base+S+'/integrations').json()['data']['plan']
check('Settings integrations reports Plan connected with real API probe', integ['integrated'] is True and integ['jar_detected'] is True and 'Connected to Plan' in integ['reason'], integ)

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.plan-grid', timeout=12000); time.sleep(.8)
    section=page.locator('section:has(h2:has-text("Plan player analytics"))')
    ptxt=section.inner_text()
    check('Players page shows native Plan player analytics table and sessions', 'Plan connected' in ptxt and 'Alex' in ptxt and 'Plan historical statistics' in ptxt and 'Recent Plan sessions' in ptxt and 'world' in ptxt and 'Plan API v1 responded' in ptxt, ptxt[:260])
    section.scroll_into_view_if_needed(); time.sleep(.3)
    page.screenshot(path='shots/200-players-plan-dark.png')
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Players Plan section no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    section.scroll_into_view_if_needed(); time.sleep(.2)
    page.screenshot(path='shots/201-mobile-plan-dark.png')
    page.set_viewport_size({'width':1440,'height':900}); time.sleep(.2)
    # Settings shows Plan connected
    page.goto(base+'/mallard/settings', wait_until='networkidle'); page.wait_for_selector('text=Plan · player analytics', timeout=8000); time.sleep(.5)
    stxt=page.locator('.page').inner_text()
    check('Settings page shows Plan integrated status and real reason', 'Plan · player analytics' in stxt and 'Integrated' in stxt and 'Connected to Plan' in stxt, stxt[:220])
    # viewer sees plan section read-only
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); vp.wait_for_selector('.plan-grid', timeout=12000); time.sleep(.5)
    check('Viewer sees Plan analytics read-only without moderation buttons', 'Plan player analytics' in vp.locator('.page').inner_text() and vp.locator('button:has-text("Kick")').count()==0)
    check('no page errors in Plan test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()
# stop server: Plan plugin webserver goes away -> honest unavailable
s.post(base+S+'/actions/stop_server/')
wait(lambda: s.get(base+S+'/overview?range=15m').json()['data']['stats']['running'] is False, 25, 0.6)
time.sleep(1)
r=s.get(base+S+'/plan'); un=r.json().get('data',{})
check('Plan status honest unavailable when server/webserver stopped', r.status_code==200 and un.get('available') is False and un.get('detected') is True and 'unavailable' in un.get('reason','').lower(), (un.get('available'), un.get('reason')))
integ2=s.get(base+S+'/integrations').json()['data']['plan']
check('Settings integrations reflects honest Plan unavailable when server stopped', integ2['integrated'] is False and integ2['jar_detected'] is True, integ2)
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
