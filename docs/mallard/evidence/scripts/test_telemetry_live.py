import json, time, requests, urllib3, os, subprocess, socket
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'; BOT=os.path.join(TMP,'bot')
results=[]; botproc=None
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
def stop_bot():
    global botproc
    if botproc is not None:
        try:
            if botproc.poll() is None: botproc.terminate()
        except Exception: pass
        try: botproc.wait(timeout=4)
        except Exception:
            try: botproc.kill()
            except Exception: pass
        botproc=None
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
SID_PATH=f'/api/v3/mallard/servers/{SID}'
# ensure server running
ov=s.get(base+SID_PATH+'/overview?range=15m').json()['data']
if not ov['stats']['running']:
    s.post(base+SID_PATH+'/actions/start_server/')
    wait(lambda: s.get(base+SID_PATH+'/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
def port_open():
    try:
        sk=socket.socket(); sk.settimeout(0.4); ok=sk.connect_ex(('127.0.0.1',25577))==0; sk.close(); return ok
    except Exception: return False
wait(port_open, 45, 0.5); time.sleep(4)
wait(lambda: requests.get('http://127.0.0.1:8765/health', headers={'Authorization':'Bearer live-test-token'}, timeout=1).status_code==200, 30, 0.5)
# plugin direct protocol
r=requests.get(f'http://127.0.0.1:8765/telemetry?server_id={SID}'); check('plugin telemetry requires auth 401', r.status_code==401, r.status_code)
r=requests.get(f'http://127.0.0.1:8765/telemetry?server_id={SID}', headers={'Authorization':'Bearer wrong'}); check('plugin telemetry rejects wrong token 401', r.status_code==401, r.status_code)
r=requests.get(f'http://127.0.0.1:8765/telemetry?server_id=bad', headers={'Authorization':'Bearer live-test-token'}); check('plugin telemetry validates server_id 400', r.status_code==400, r.status_code)
r=requests.post(f'http://127.0.0.1:8765/telemetry?server_id={SID}', headers={'Authorization':'Bearer live-test-token'}); check('plugin telemetry rejects POST 405', r.status_code==405, r.status_code)
p=requests.get(f'http://127.0.0.1:8765/telemetry?server_id={SID}', headers={'Authorization':'Bearer live-test-token'}).json()
check('live plugin telemetry returns available snapshot', p.get('available') is True and len(p.get('tps',[]))==3 and p.get('mspt') is not None and p.get('jvm',{}).get('max_bytes',0)>0 and len(p.get('worlds',[]))>=1, {k:p.get(k) for k in ['available','tps','mspt']})
# connect bot for ping/player world
botproc=subprocess.Popen(['node','bot.js','Alex'], cwd=BOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(4.5)
r=requests.get(base+SID_PATH+'/telemetry', verify=False); check('unauth telemetry API rejected 403', r.status_code==403, r.status_code)
r=v.get(base+SID_PATH+'/telemetry'); vd=r.json().get('data') or {}; check('viewer reads live telemetry read-only', r.status_code==200 and vd.get('telemetry',{}).get('available') is True, r.status_code)
t=s.get(base+SID_PATH+'/telemetry').json()['data']['telemetry']
check('backend telemetry API returns real TPS/MSPT/JVM/worlds/players', t['available'] is True and t['source']=='mallard-bridge' and len(t['tps'])==3 and all(0<=x<=20 for x in t['tps']) and t['mspt'] is not None and t['jvm']['used_bytes']>0 and t['jvm']['max_bytes']>0 and len(t['jvm']['garbage_collectors'])>=1 and any(w['name']=='world' and w['entities']>0 and w['loaded_chunks']>0 for w in t['worlds']), {k:t.get(k) for k in ['available','tps','mspt','source']})
al=[x for x in t['players'] if x['name']=='Alex']; check('backend telemetry includes real online player ping from Paper', al and al[0]['ping_ms']>=0 and al[0]['world']=='world', al)
pl=s.get(base+SID_PATH+'/players').json()['data']
pa=[x for x in pl.get('profiles',[]) if x['name']=='Alex']
check('players API merges live Paper ping into online profile', pa and pa[0].get('ping_ms') is not None and pa[0]['ping_ms']>=0 and pl.get('telemetry_available') is True, pa[0].get('ping_ms') if pa else None)
ov=s.get(base+SID_PATH+'/overview?range=15m').json()['data']
check('overview API includes bridge telemetry', ov.get('telemetry',{}).get('available') is True and len(ov['telemetry'].get('tps',[]))==3)

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    ovtxt=page.locator('.page').inner_text()
    check('Overview shows real TPS/MSPT metric when bridge telemetry is live', 'Not reported' not in ovtxt.split('TPS / MSPT')[1][:160] and 'TPS' in ovtxt.split('TPS / MSPT')[1][:160] and 'Mallard Bridge telemetry' in ovtxt, ovtxt[:220])
    page.screenshot(path='shots/180-overview-telemetry-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.telemetry-card', timeout=10000); time.sleep(1)
    ttxt=page.locator('.telemetry-card').inner_text(); ptxt=page.locator('.page').inner_text()
    check('Performance shows live bridge telemetry section with TPS/MSPT/JVM/GC/worlds', 'Bridge live' in ttxt and 'TPS (1m / 5m / 15m)' in ttxt and 'MSPT' in ttxt and 'JVM heap used / max' in ttxt and 'Garbage collectors' in ttxt and 'Per-world statistics' in ttxt and 'world' in ttxt, ttxt[:260])
    check('Performance metric cards show real TPS and entity/chunk counts', 'Not reported' not in ptxt.split('TPS / MSPT')[1][:180] and 'entities' in ptxt and 'loaded chunks' in ptxt and 'Mallard Bridge telemetry' in ptxt, ptxt[:220])
    page.screenshot(path='shots/181-performance-telemetry-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.profile-detail', timeout=10000); time.sleep(.8)
    detail=page.locator('.profile-detail').inner_text()
    check('Players profile shows real Paper ping when bridge is live', 'PAPER TELEMETRY' in detail.upper() and 'ms' in detail.lower() and "not reported by crafty's ping sample" not in detail.lower(), detail[:260])
    page.screenshot(path='shots/182-players-ping-dark.png')
    page.set_viewport_size({'width':390,'height':844}); page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.telemetry-card', timeout=10000); time.sleep(.8)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Performance telemetry no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/183-mobile-performance-telemetry-dark.png')
    check('no page errors in telemetry test', len(errs)==0, errs[:3])
    c.close(); b.close()
stop_bot(); time.sleep(1)
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
