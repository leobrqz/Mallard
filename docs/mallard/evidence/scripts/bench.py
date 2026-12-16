import json, time, statistics, requests, urllib3, psutil, os, subprocess
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'
creds=json.load(open('crafty/app/config/default-creds.txt'))
SID='6063880d-1ff5-4616-95ac-601fd7c190da'
out={}

s=requests.Session(); s.verify=False
s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
def lat(path):
    ts=[]
    for _ in range(25):
        t0=time.perf_counter(); r=s.get(base+path); ts.append((time.perf_counter()-t0)*1000)
        assert r.status_code==200, (path, r.status_code)
    ts.sort()
    return {'p50_ms': round(statistics.median(ts),2), 'p95_ms': round(ts[int(len(ts)*0.95)-1],2), 'min_ms': round(ts[0],2), 'max_ms': round(ts[-1],2)}
out['api']={
 'me': lat('/api/v3/mallard/me'),
 'overview_1h': lat(f'/api/v3/mallard/servers/{SID}/overview?range=1h'),
 'console_context': lat(f'/api/v3/mallard/servers/{SID}/console/context'),
 'console_logs_limit200': lat(f'/api/v3/mallard/servers/{SID}/console/logs?limit=200'),
}
# process memory
procs=[]
for p in psutil.process_iter(['pid','name','cmdline','memory_info','cpu_percent']):
    try:
        cmd=' '.join(p.info['cmdline'] or [])
        if 'main.py' in cmd and 'python' in (p.info['name'] or '').lower():
            procs.append(('crafty_backend', p.info['pid'], round(p.info['memory_info'].rss/1024/1024,1), round(p.info['memory_info'].private/1024/1024,1) if hasattr(p.info['memory_info'],'private') else None))
        if p.info['name'] and p.info['name'].lower()=='java.exe' and 'paper' not in cmd.lower():
            if 'server.jar' in cmd:
                procs.append(('paper_server_java', p.info['pid'], round(p.info['memory_info'].rss/1024/1024,1), None))
    except Exception: pass
out['processes']=procs
out['host_stats']=s.get(base+'/api/v2/crafty/stats/').json()['data']

with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page()
    t0=time.perf_counter(); page.goto(base+'/mallard/', wait_until='networkidle'); out['login_page_load_ms']=round((time.perf_counter()-t0)*1000,1)
    page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password'])
    t0=time.perf_counter(); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); out['login_to_overview_usable_ms']=round((time.perf_counter()-t0)*1000,1)
    page.goto(base+f'/mallard/servers/{SID}/console', wait_until='networkidle'); page.wait_for_selector('.stream-pill:has-text("Live")'); page.wait_for_selector('.log-row'); time.sleep(0.8)
    samples=page.evaluate("""async () => {
      const input=document.querySelector('input.cmd-input');
      input.focus();
      const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
      const queries=['g','ga','gam','game','gamer','gameru','gamerul','gamerule','gamerule ','gamerule k','gamerule keep','gamerule keepInventory','whitelist ','whitelist a','whitelist add ','whitelist add A','whitelist add Al','gamemode ','gamemode c','gamemode creative ','gamemode creative A','tp ','tp A','give A','say hello','execute ','time ','weather ','effect '];
      const times=[];
      for (const q of queries) {
        setter.call(input,q); input.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:q.slice(-1)}));
        await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
        times.push(performance.now());
      }
      // measure per change relative to event dispatch after Svelte flush + paint
      const durations=[];
      for (const q of queries) {
        const t0=performance.now();
        setter.call(input,q); input.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:q.slice(-1)}));
        await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
        durations.push(performance.now()-t0);
      }
      durations.sort((a,b)=>a-b);
      return {n:durations.length, p50:Math.round(durations[Math.floor(durations.length*0.5)]*100)/100, p95:Math.round(durations[Math.floor(durations.length*0.95)]*100)/100, max:Math.round(durations[durations.length-1]*100)/100};
    }""")
    out['autocomplete_input_to_next_paint_2raf_ms']=samples
    # bundle resources timing
    out['console_navigation_transfer']=page.evaluate("() => { const e=performance.getEntriesByType('resource').filter(r=>r.name.includes('/static/mallard/assets/')); return {count:e.length, transferKB: Math.round(e.reduce((a,r)=>a+(r.transferSize||0),0)/1024)} }")
    b.close()

# bundle sizes
dist='crafty/app/frontend/static/mallard/assets'
sizes={}
for f in os.listdir(dist):
    if f.startswith('index-') and f.endswith(('.js','.css')):
        sizes[f]=round(os.path.getsize(os.path.join(dist,f))/1024,1)
out['bundle_kb']=sizes
out['bundle_total_kb']=round(sum(os.path.getsize(os.path.join(dist,f)) for f in os.listdir(dist))/1024,1)
print(json.dumps(out, indent=2))
open('benchmark.json','w').write(json.dumps(out, indent=2))
