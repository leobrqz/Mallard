import json, time, requests, urllib3, os, sqlite3, subprocess, socket
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
BOT=os.path.join(TMP,'bot')
results=[]
procs=[]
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
def start_bot(name):
    p=subprocess.Popen(['node','bot.js',name], cwd=BOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append((name,p)); return p
def stop_bots():
    for name,p in list(procs):
        try:
            if p.poll() is None: p.terminate()
        except Exception: pass
    for name,p in list(procs):
        try: p.wait(timeout=4)
        except Exception:
            try: p.kill()
            except Exception: pass
    procs.clear()

s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
P=f'/api/v3/mallard/servers/{SID}/players'
# clear sessions for deterministic run
db_file=os.path.join(TMP,'crafty','app','config','db','mallard_metrics.sqlite')
if os.path.exists(db_file):
    try:
        conn=sqlite3.connect(db_file); conn.execute('DELETE FROM player_sessions WHERE server_id=?',(SID,)); conn.commit(); conn.close()
    except sqlite3.OperationalError:
        pass
# ensure server running
ov=s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']
if not ov['stats']['running']:
    s.post(base+f'/api/v3/mallard/servers/{SID}/actions/start_server/')
    wait(lambda: s.get(base+f'/api/v3/mallard/servers/{SID}/overview?range=15m').json()['data']['stats']['running'] is True, 45, 0.8)
def port_open():
    try:
        sk=socket.socket(); sk.settimeout(0.4); ok=sk.connect_ex(('127.0.0.1',25577))==0; sk.close(); return ok
    except Exception:
        return False
wait(port_open, 45, 0.5); time.sleep(3)
r=requests.get(base+P, verify=False); check('unauth players GET rejected 403', r.status_code==403, r.status_code)
r=v.get(base+P); vd=r.json().get('data') or {}; check('viewer can read profiles and session tracking read-only', r.status_code==200 and 'profiles' in vd and 'tracking' in vd and vd.get('permissions',{}).get('players') is False, r.status_code)
# start two bots
start_bot('Alex'); start_bot('Steve')
time.sleep(4.5)
live=s.get(base+P).json()['data']
prof_live={p['name']:p for p in live.get('profiles',[])}
al=prof_live.get('Alex') or {}; st=prof_live.get('Steve') or {}
check('real bots online and profiles show current sessions from log', live['stats']['online']==2 and al.get('online') is True and st.get('online') is True and al.get('current_session_start') and st.get('current_session_start') and al.get('current_session_seconds',-1)>=2, {k:{kk:(al.get(kk) if kk in al else None) for kk in ['online','current_session_start','current_session_seconds','playtime_seconds','session_count']} for k in ['Alex']})
check('active sessions recorded with real join timestamps', al.get('session_count',0)>=1 and al.get('sessions') and al['sessions'][0]['active'] is True and al['sessions'][0]['joined'] and al['sessions'][0]['source']=='log' and al['playtime_seconds']>=al['current_session_seconds'], al.get('sessions',[])[:1])
check('activity calendar includes 30 days and today playtime', len(al.get('activity',[]))==30 and al['activity'][-1]['seconds']>=1, al.get('activity',[])[-2:])
# wait a bit then disconnect bots to produce leave lines
time.sleep(3.2)
stop_bots()
wait(lambda: s.get(base+P).json()['data']['stats']['online']==0, 10, 0.5)
time.sleep(0.5)
off=s.get(base+P).json()['data']
prof_off={p['name']:p for p in off.get('profiles',[])}
al2=prof_off.get('Alex') or {}; st2=prof_off.get('Steve') or {}
sess=al2.get('sessions',[{}])[0] if al2.get('sessions') else {}
check('bot disconnect closes sessions with real duration', off['stats']['online']==0 and al2.get('online') is False and sess.get('active') is False and sess.get('left') and sess.get('duration_seconds',0)>=5 and al2.get('playtime_seconds',0)>=sess.get('duration_seconds',1), sess)
check('both players have recorded sessions and retained playtime', st2.get('session_count',0)>=1 and st2.get('playtime_seconds',0)>=5, {k:(v.get('session_count'),v.get('playtime_seconds')) for k,v in prof_off.items() if k in ('Alex','Steve')})
conn=sqlite3.connect(db_file); rows=conn.execute('SELECT player,joined_ts,left_ts,source FROM player_sessions WHERE server_id=? ORDER BY id',(SID,)).fetchall(); conn.close()
check('player sessions persisted in metrics SQLite store', len(rows)>=2 and all(r[2] is not None and r[3]=='log' for r in rows), rows[:4])

# UI with Alex online
start_bot('Alex'); time.sleep(3.5)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.profile-detail', timeout=10000); time.sleep(.7)
    txt=page.locator('.page').inner_text()
    check('Players page shows skin avatars and selected online profile', page.locator('.player-item .player-avatar').count()>=1 and ('img' in page.locator('.player-item .player-avatar').first.inner_html() or page.locator('.player-item .player-avatar').first.inner_text().strip()!='') and 'Player profiles & session history' in txt and 'Alex' in page.locator('.profile-detail').inner_text(), txt[:200])
    low=txt.lower()
    check('Profile detail shows session, playtime, 30-day heatmap and honest ping state', 'recorded playtime' in low and 'current session' in low and '30-day activity' in low and 'recent sessions' in low and "not reported by crafty's ping sample" in low and page.locator('.heatmap .heat').count()==30 and page.locator('.session-row').count()>=1, page.locator('.profile-detail').inner_text()[:260])
    check('Online player still has existing moderation controls', page.locator('.player-item button:has-text("Op"), .player-item button:has-text("Deop")').count()>=1 and page.locator('.player-item button:has-text("Kick")').count()>=1 and page.locator('.player-item button:has-text("Ban")').count()>=1 and page.locator('.player-item button:has-text("Profile")').count()>=1)
    page.screenshot(path='shots/170-players-profiles-dark.png')
    # choose Steve offline profile
    page.locator('.profile-row:has-text("Steve")').click(); time.sleep(.4)
    detail=page.locator('.profile-detail').inner_text()
    check('Selecting offline Steve shows prior closed session from log', 'Steve' in detail and 'Offline' in detail and 'Left ' in detail and page.locator('.session-dot.live').count()==0 and 's' in detail, detail[:220])
    page.screenshot(path='shots/171-players-session-history-dark.png')
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Players profiles page no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/172-mobile-players-profiles-dark.png')
    # viewer read-only sees profiles but no moderation actions
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); vp.wait_for_selector('.profile-detail', timeout=10000); time.sleep(.5)
    check('Viewer sees profiles read-only without moderation actions', 'Player profiles & session history' in vp.locator('.page').inner_text() and vp.locator('button:has-text("Kick")').count()==0 and vp.locator('button:has-text("Profile")').count()>=1)
    check('no page errors in players profiles test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()
stop_bots(); time.sleep(1.5)
wait(lambda: s.get(base+P).json()['data']['stats']['online']==0, 10, 0.5)
final=s.get(base+P).json()['data']
check('closing session after UI test leaves no online bots', final['stats']['online']==0 and len(final.get('profiles',[]))>=2, final['stats']['online'])
# leave server running for subsequent tests
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
