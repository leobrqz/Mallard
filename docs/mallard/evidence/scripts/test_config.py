import json, time, requests, urllib3
from playwright.sync_api import sync_playwright
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; TMP=r'C:\Users\Conta\AppData\Local\Temp\mallard-107'; creds=json.load(open(TMP+r'\crafty\app\config\default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(n,c,e=''):
    results.append((n,bool(c),e)); print(('PASS ' if c else 'FAIL ')+n+((' :: '+str(e)) if e else ''), flush=True)
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
r=v.patch(base+f'/api/v2/servers/{SID}/', json={'auto_start_delay': 99}); check('viewer config PATCH rejected 403', r.status_code==403, r.status_code)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page(); errs=[]
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(.8)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.click('button.nav-item:has-text("Config")'); page.wait_for_url('**/config**'); page.wait_for_selector('.config-form', timeout=8000); time.sleep(.8)
    vals=page.locator('.config-form input').evaluate_all('els=>els.map(e=>e.value)')
    check('Config page loads real server fields from preserved API', 'Survival' in vals and any('server.jar' in x for x in vals) and any('nogui' in x for x in vals), vals[:4])
    page.screenshot(path='shots/90-config-dark.png')
    delay=page.locator('label:has-text("Autostart delay") input')
    check('Autostart delay shows real stored value 10', delay.input_value()=='10', delay.input_value())
    delay.fill('12'); time.sleep(.2)
    check('Config page marks unsaved changes banner', page.locator('.banner.info:has-text("unsaved changes")').count()==1)
    page.click('button:has-text("Save configuration")'); page.wait_for_selector('.toast:has-text("configuration saved")', timeout=6000); time.sleep(.6)
    data=s.get(base+f'/api/v2/servers/{SID}/').json()['data']; check('Config save persists via Crafty API', data['auto_start_delay']==12, data['auto_start_delay'])
    delay=page.locator('label:has-text("Autostart delay") input'); delay.fill('10'); page.click('button:has-text("Save configuration")'); page.wait_for_timeout(1000)
    data=s.get(base+f'/api/v2/servers/{SID}/').json()['data']; check('Config restore original value 10', data['auto_start_delay']==10, data['auto_start_delay'])
    page.set_viewport_size({'width':390,'height':844}); time.sleep(.3)
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})'); check('mobile Config no horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.screenshot(path='shots/91-mobile-config-dark.png')
    check('no page errors in config test', len(errs)==0, errs[:3])
    c.close(); b.close()
fails=[x for x in results if not x[1]]; print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
