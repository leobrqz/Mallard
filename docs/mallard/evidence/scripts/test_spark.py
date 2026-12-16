import json, time, requests, urllib3, re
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
SID_PATH=f'/api/v3/mallard/servers/{SID}'
# ensure server running
if not s.get(base+SID_PATH+'/spark').json()['data']['server_running']:
    s.post(base+SID_PATH+'/actions/start_server/')
    wait(lambda: s.get(base+SID_PATH+'/spark').json()['data']['server_running'] is True, 45, 0.8)
r=requests.get(base+SID_PATH+'/spark', verify=False); check('unauth spark GET rejected 403', r.status_code==403, r.status_code)
r=requests.post(base+SID_PATH+'/spark/profile', json={'timeout_seconds':15}, verify=False); check('unauth spark start rejected 403', r.status_code==403, r.status_code)
g=s.get(base+SID_PATH+'/spark').json()['data']
initial_urls={r['url'] for r in g['reports']}
check('spark detected honestly from real Paper server', g['available'] is True and g['source'] in ('bundled','paper_bundled','plugin','configured') and g['server_running'] is True, {k:g.get(k) for k in ['available','source','reason','server_running']})
check('spark GET exposes permission flags for admin', g['permissions']['commands'] is True)
integ=s.get(base+SID_PATH+'/integrations').json()['data']['spark']
check('Settings integrations now reports spark integrated from real detection', integ['integrated'] is True and 'spark' in integ['reason'].lower(), integ)
r=v.get(base+SID_PATH+'/spark'); vg=r.json().get('data') or {}; check('viewer can read spark reports without command permission', r.status_code==200 and vg.get('available') is True and vg.get('permissions',{}).get('commands') is False)
r=v.post(base+SID_PATH+'/spark/profile', json={'timeout_seconds':15}); check('viewer spark start rejected 403', r.status_code==403, r.status_code)
for bad, name in [
    ({'timeout_seconds':5}, 'timeout below 10s rejected 400'),
    ({'timeout_seconds':121}, 'timeout above 120s rejected 400'),
    ({'timeout_seconds':'30'}, 'non-integer timeout rejected 400'),
    ({'timeout_seconds':True}, 'boolean timeout rejected 400'),
    ({'timeout_seconds':30,'bogus':1}, 'unknown spark field rejected 400'),
]:
    r=s.post(base+SID_PATH+'/spark/profile', json=bad); check(name, r.status_code==400, (r.status_code, r.text[:110]))

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.spark-card', timeout=8000); time.sleep(.8)
    txt=page.locator('.spark-card').inner_text()
    check('Performance shows spark diagnostics card with real bundled detection', 'spark profiler diagnostics' in txt and ('spark bundled' in txt or 'spark plugin' in txt or 'spark configured' in txt) and 'Retained reports' in txt, txt[:200])
    check('Admin sees Start spark profile enabled while server online', not page.locator('.spark-card button:has-text("Start spark profile")').is_disabled() and page.locator('.spark-timeout select').input_value()=='30')
    page.screenshot(path='shots/140-performance-spark-dark.png')
    # cancel confirmation path
    page.click('.spark-card button:has-text("Start spark profile")'); page.wait_for_selector('.dialog'); time.sleep(.3)
    dt=page.locator('.dialog').inner_text()
    check('Spark confirmation warns about external upload and timeout', 'Start a spark profiling session on Survival?' in dt and 'spark.lucko.me' in dt and 'external service' in dt and 'Timeout 30s' in dt, dt[:220])
    page.click('.dialog button:has-text("Cancel")'); time.sleep(.4)
    check('Cancelling spark confirmation does not start a session', page.locator('.dialog').count()==0 and s.get(base+SID_PATH+'/spark').json()['data']['running'] is False)
    # actually start session from UI
    page.click('.spark-card button:has-text("Start spark profile")'); page.wait_for_selector('.dialog'); time.sleep(.2)
    page.click('.dialog button:has-text("Start profiling")')
    page.wait_for_selector('.toast:has-text("spark profiling queued")', timeout=8000)
    started=wait(lambda: s.get(base+SID_PATH+'/spark').json()['data']['running'] is True, 8)
    st=s.get(base+SID_PATH+'/spark').json()['data']
    check('spark profiler session running with real timeout and remaining time', started and st['active']['timeout_seconds']==30 and 0 <= st['active']['remaining_seconds'] <= 30, st.get('active'))
    check('UI polling shows profiling in progress state', wait(lambda: page.locator('.spark-active:has-text("Profiling in progress")').count()==1, 6))
    page.screenshot(path='shots/141-performance-spark-running-dark.png')
    r=s.post(base+SID_PATH+'/spark/profile', json={'timeout_seconds':30}); check('concurrent spark session rejected 409', r.status_code==409 and r.json().get('error')=='SPARK_ALREADY_RUNNING', (r.status_code, r.text[:120]))
    done=wait(lambda: (lambda d: d['running'] is False and any(r['url'] not in initial_urls for r in d['reports']))(s.get(base+SID_PATH+'/spark').json()['data']), 55, 1.0)
    st=s.get(base+SID_PATH+'/spark').json()['data']
    new_reports=[r for r in st['reports'] if r['url'] not in initial_urls]
    rep=new_reports[0] if new_reports else {}
    check('spark session completes and new report URL retained from real log', done and re.match(r'^https://spark\.lucko\.me/[A-Za-z0-9]+$', rep.get('url','')) is not None and rep.get('source')=='server log', rep)
    check('UI polling shows retained report link', wait(lambda: page.locator(f'.spark-reports a[href="{rep.get("url")}"]').count()>=1, 10))
    hrefs=page.locator('.spark-reports a').evaluate_all('(els) => els.map((e) => e.getAttribute("href"))')
    check('UI report link points to the real spark report URL', rep.get('url') in hrefs, (hrefs[:4], rep.get('url')))
    page.screenshot(path='shots/142-performance-spark-report-dark.png')
    # persistence file bounded/exists
    import os
    store=os.path.join(TMP,'crafty','app','config','db','servers',SID,'mallard_spark_reports.json')
    stored=json.load(open(store,encoding='utf-8')) if os.path.exists(store) else []
    check('report reference persisted in bounded per-server store', any(r.get('url')==rep.get('url') for r in stored), store)
    # mobile
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.4)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Performance spark card no overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/143-mobile-performance-spark-dark.png')
    page.set_viewport_size({'width':1440,'height':900}); time.sleep(.2)
    # viewer sees read-only
    vc=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); vp=vc.new_page(); vp.goto(base+'/mallard/login', wait_until='networkidle'); vp.fill('input[name=username]','viewer'); vp.fill('input[name=password]','ViewerPass!123'); vp.click('button[type=submit]'); vp.wait_for_url('**/overview**'); vp.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); vp.wait_for_selector('.spark-card', timeout=8000); time.sleep(.6)
    vt=vp.locator('.spark-card').inner_text()
    check('Viewer sees spark reports read-only with Commands hint', vp.locator('.spark-card button:has-text("Start spark profile")').is_disabled() and 'requires the Commands permission' in vt and vp.locator('.spark-reports a').count()>=1, vt[:210])
    check('no page errors in spark test', len(errs)==0, errs[:3])
    vc.close(); c.close(); b.close()

fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
