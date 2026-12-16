import json, time
from playwright.sync_api import sync_playwright
base='https://127.0.0.1:8443'; creds=json.load(open('crafty/app/config/default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    c=b.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True); page=c.new_page()
    page.goto(base+'/mallard/', wait_until='networkidle'); page.fill('input[name=username]','admin'); page.fill('input[name=password]',creds['password']); page.click('button[type=submit]'); page.wait_for_url('**/overview**'); page.wait_for_selector('text=Performance timeline'); time.sleep(1.2)
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.player-item', timeout=10000); time.sleep(1)
    page.screenshot(path='shots/60-players-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/performance?range=1h', wait_until='networkidle'); page.wait_for_selector('.chart canvas', timeout=10000); time.sleep(1.2)
    page.screenshot(path='shots/61-performance-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/backups', wait_until='networkidle'); page.wait_for_selector('.policy', timeout=10000); time.sleep(1)
    page.screenshot(path='shots/62-backups-dark.png')
    # light theme captures
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.4)
    page.screenshot(path='shots/63-backups-light.png')
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.player-item'); time.sleep(.6)
    page.screenshot(path='shots/64-players-light.png')
    page.goto(base+f'/mallard/servers/{SID}/overview', wait_until='networkidle'); page.wait_for_selector('text=Performance timeline'); time.sleep(1.2)
    page.screenshot(path='shots/65-overview-light-with-backup.png')
    # mobile pages dark
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(.3)
    page.set_viewport_size({'width':390,'height':844})
    page.goto(base+f'/mallard/servers/{SID}/performance', wait_until='networkidle'); page.wait_for_selector('.chart canvas'); time.sleep(1)
    page.screenshot(path='shots/66-mobile-performance-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/backups', wait_until='networkidle'); page.wait_for_selector('.policy'); time.sleep(.8)
    page.screenshot(path='shots/67-mobile-backups-dark.png')
    page.goto(base+f'/mallard/servers/{SID}/players', wait_until='networkidle'); page.wait_for_selector('.player-item'); time.sleep(.8)
    page.screenshot(path='shots/68-mobile-players-dark.png')
    b.close()
