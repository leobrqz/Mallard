import json, time, re, os, sys, requests, urllib3
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
urllib3.disable_warnings()
base='https://127.0.0.1:8443'
creds=json.load(open('crafty/app/config/default-creds.txt'))
SID='6063880d-1ff5-4616-95ac-601fd7c190da'
results=[]
def check(name, cond, extra=''):
    results.append((name, bool(cond), extra))
    print(('PASS ' if cond else 'FAIL ')+name+((' :: '+str(extra)) if extra else ''), flush=True)
def wait(cond, timeout=10, step=0.2):
    t0=time.time()
    while time.time()-t0<timeout:
        try:
            v=cond()
            if v: return v
        except Exception: pass
        time.sleep(step)
    return None

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    ctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True, device_scale_factor=1)
    ctx.add_init_script("""
      (function(){
        const Orig = window.WebSocket;
        function Wrapped(url, protocols) {
          const ws = protocols === undefined ? new Orig(url) : new Orig(url, protocols);
          window.__mallardSockets = window.__mallardSockets || [];
          window.__mallardSockets.push(ws);
          return ws;
        }
        Wrapped.prototype = Orig.prototype;
        ['CONNECTING','OPEN','CLOSING','CLOSED'].forEach(k => Wrapped[k] = Orig[k]);
        window.WebSocket = Wrapped;
      })();
    """)
    page=ctx.new_page()
    console_errors=[]
    page.on('console', lambda m: console_errors.append(f'{m.type}: {m.text}') if m.type=='error' and '401' not in m.text and '403' not in m.text and '404' not in m.text else None)
    page.on('pageerror', lambda e: console_errors.append(f'pageerror: {e}'))

    # ---- login
    page.goto(base+'/mallard/', wait_until='networkidle')
    check('login screen shown at /mallard/', page.url.endswith('/mallard/login') and page.locator('h2:has-text("Sign in")').count()==1)
    page.fill('input[name=username]', 'admin')
    page.fill('input[name=password]', creds['password'])
    page.click('button[type=submit]')
    page.wait_for_url('**/overview**', timeout=15000)
    page.wait_for_selector('text=Performance timeline', timeout=10000)
    time.sleep(2)
    check('overview loads after login', page.locator('h1:has-text("Survival")').count()==1)
    check('overview shows real Paper version', page.locator('text=Paper 1.21.4').count()>0)
    check('overview shows real player Alex', page.locator('.player-name:has-text("Alex")').count()>0)
    check('overview shows unreported TPS honestly', page.locator('text=Not reported').count()>0)
    backup_metric=page.locator('.metric:has-text("Latest backup")').inner_text()
    check('overview shows real backup status from Crafty', ('.zip' in backup_metric) or ('None yet' in backup_metric) or ('Standby' in backup_metric), backup_metric)
    page.screenshot(path='shots/10-overview-light.png')

    # ---- console
    page.click('button.nav-item:has-text("Console")')
    page.wait_for_url('**/console**', timeout=10000)
    page.wait_for_selector('.log-row', timeout=10000)
    page.wait_for_selector('.stream-pill:has-text("Live")', timeout=10000)
    time.sleep(1)
    check('console shows live badge', page.locator('.stream-pill:has-text("Live")').count()==1)
    check('console shows Paper 1.21.4 index', page.locator('.index-badge:has-text("Paper 1.21.4")').count()==1)
    check('console shows bridge boundary honest', page.locator('text=Paper bridge not installed').count()==1)
    log_texts=page.locator('.log-row .line-text').all_inner_texts()
    check('console shows real logs from server', len(log_texts)>0 and any('INFO]' in t or 'WARN]' in t for t in log_texts) and all(t.strip() for t in log_texts), log_texts[:1])
    check('live log rows contain no empty artifacts', all(t.strip() for t in log_texts))
    inp=page.locator('input.cmd-input')

    # autocomplete: ga, arrows, Escape
    inp.click(); inp.type('ga', delay=30)
    page.wait_for_selector('.suggest-row')
    labels=page.locator('.suggest-label').all_inner_texts()
    check('ga filters gamemode/gamerule/defaultgamemode', labels[:2]==['gamemode','gamerule'] and 'defaultgamemode' in labels, labels)
    active0=page.locator('.suggest-row.active .suggest-label').inner_text()
    page.keyboard.press('ArrowDown')
    active1=page.locator('.suggest-row.active .suggest-label').inner_text()
    page.keyboard.press('ArrowUp')
    active2=page.locator('.suggest-row.active .suggest-label').inner_text()
    check('arrow keys move suggestion active row', active0=='gamemode' and active1=='gamerule' and active2=='gamemode', (active0,active1,active2))
    page.keyboard.press('Escape')
    time.sleep(0.3)
    check('Escape dismisses autocomplete', page.locator('.suggest-popup').count()==0)

    # Tab accept command -> gamemode , then arg modes
    inp.fill(''); inp.type('gamemode', delay=20); page.keyboard.press('Tab'); time.sleep(0.3)
    check('Tab accepts command suggestion with trailing space', inp.input_value()=='gamemode ', inp.input_value())
    labels=page.locator('.suggest-label').all_inner_texts()
    check('gamemode lists valid modes', set(['survival','creative','adventure','spectator']).issubset(set(labels)), labels)
    inp.type('creative ', delay=20); time.sleep(0.3)
    labels=page.locator('.suggest-label').all_inner_texts()
    check('gamemode creative lists real player Alex and selectors', 'Alex' in labels and '@a' in labels, labels)
    page.screenshot(path='shots/11-console-autocomplete-player-light.png')
    inp.type('Al', delay=30); time.sleep(0.3)
    labels=page.locator('.suggest-label').all_inner_texts()
    check('typing Al filters to Alex', labels==['Alex'], labels)
    page.keyboard.press('Tab'); time.sleep(0.3)
    check('Tab replaces only current argument with player', inp.input_value()=='gamemode creative Alex ', repr(inp.input_value()))

    # whitelist add Al
    inp.fill(''); inp.type('whitelist add Al', delay=20); time.sleep(0.3)
    labels=page.locator('.suggest-label').all_inner_texts()
    check('whitelist add Al suggests Alex', 'Alex' in labels, labels)
    page.keyboard.press('Tab'); time.sleep(0.2)
    check('whitelist add player completion keeps args', inp.input_value().startswith('whitelist add Alex'), repr(inp.input_value()))

    # Enter accepts selected suggestion without sending
    inp.fill(''); inp.type('ga', delay=20); time.sleep(0.2)
    before_rows=page.locator('.log-row').count()
    page.keyboard.press('Enter'); time.sleep(0.4)
    check('Enter accepts suggestion without sending', inp.input_value()=='gamemode ' and page.locator('.log-row').count()==before_rows, repr(inp.input_value()))
    # Enter with popup closed must not send
    inp.fill(''); inp.type('say mallard accidental enter check', delay=10); time.sleep(0.3)
    check('say text has popup closed', page.locator('.suggest-popup').count()==0)
    before_rows=page.locator('.log-row').count()
    page.keyboard.press('Enter'); time.sleep(1.0)
    check('Enter with no suggestions does not send or clear', inp.input_value()=='say mallard accidental enter check' and page.locator('.log-row').count()==before_rows, repr(inp.input_value()))
    check('no accidental say output in logs', page.locator('.log-row:has-text("mallard accidental enter check")').count()==0)

    # unknown command hint
    inp.fill(''); inp.type('myplugin arg', delay=10); time.sleep(0.3)
    hint=page.locator('.hint-left').inner_text()
    check('unknown command gets nonblocking hint', 'not in the local' in hint or 'sent as typed' in hint, hint)
    inp.fill('')

    # Ctrl+Enter sends a unique command and live log arrives over WebSocket
    token=str(int(time.time()))
    inp.click(); inp.type(f'say mallard-live-{token}', delay=10); time.sleep(0.2)
    page.keyboard.press('Control+Enter')
    page.wait_for_selector(f'.log-row:has-text("mallard-live-{token}")', timeout=12000)
    check('Ctrl+Enter executes command via backend and live log arrives', inp.input_value()=='', repr(inp.input_value()))
    page.wait_for_selector('.toast:has-text("Command sent")', timeout=3000)

    # send button executes
    inp.click(); inp.type('list', delay=20); time.sleep(0.2); page.click('button.send-btn')
    page.wait_for_function('document.querySelector("input.cmd-input").value === ""', timeout=8000); time.sleep(0.8)
    inp.type('seed', delay=20); time.sleep(0.2); page.click('button.send-btn')
    page.wait_for_function('document.querySelector("input.cmd-input").value === ""', timeout=8000); time.sleep(0.8)
    check('Send button executes commands via backend', True)
    # history up/down when popup closed
    page.keyboard.press('ArrowUp'); time.sleep(0.2)
    up1=inp.input_value()
    page.keyboard.press('ArrowUp'); time.sleep(0.2)
    up2=inp.input_value()
    page.keyboard.press('ArrowDown'); time.sleep(0.2)
    down1=inp.input_value()
    page.keyboard.press('ArrowDown'); time.sleep(0.2)
    down2=inp.input_value()
    check('Up/Down navigate bounded history', up1=='seed' and up2=='list' and down1=='seed' and down2=='', (up1,up2,down1,down2))
    # sensitive command excluded from history
    inp.click(); inp.type('op Alex', delay=10); page.keyboard.press('Control+Enter'); time.sleep(0.8)
    inp.fill(''); time.sleep(0.2)
    page.keyboard.press('ArrowUp'); time.sleep(0.2)
    check('sensitive command stays out of history', inp.input_value()!='op Alex', repr(inp.input_value()))
    inp.fill('')

    # severity filter and search
    page.click('button.filter-chip.warn'); time.sleep(0.4)
    levels=page.locator('.log-row').evaluate_all('els => els.map(e => e.dataset.level)')
    check('severity filter Warn shows only warn rows', len(levels)>0 and all(l=='warn' for l in levels), set(levels))
    page.click('button.filter-chip:has-text("All")')
    page.fill('.search-box input', 'joined the game'); time.sleep(0.4)
    texts=page.locator('.log-row .line-text').all_inner_texts()
    check('search filter narrows lines', len(texts)>0 and all('joined the game' in t for t in texts), texts[:2])
    page.fill('.search-box input', ''); time.sleep(0.4)

    # pause scrolling preserves position and shows new lines
    page.click('button:has-text("Pause")'); time.sleep(0.3)
    check('Pause toggles to Resume', page.locator('button:has-text("Resume")').count()==1)
    inp.click(); inp.type(f'say paused-{token}', delay=10); page.keyboard.press('Control+Enter')
    page.wait_for_selector('button.jump-latest.has-new', timeout=10000)
    jump_text=page.locator('button.jump-latest').inner_text()
    check('paused console counts new lines', 'new line' in jump_text, jump_text)
    page.click('button.jump-latest'); time.sleep(0.5)
    check('jump to latest resumes auto-scroll', page.locator('button:has-text("Pause")').count()==1)

    # copy logs clipboard
    ctx.grant_permissions(['clipboard-read','clipboard-write'])
    page.click('button:has-text("Copy")'); time.sleep(0.4)
    clip=page.evaluate('navigator.clipboard.readText()')
    check('Copy copies visible log lines', 'joined the game' in clip or f'paused-{token}' in clip, clip[:60])

    # reconnect simulation by closing the live socket from the client side
    sock_count=page.evaluate('window.__mallardSockets.length')
    page.evaluate('window.__mallardSockets[window.__mallardSockets.length - 1].close()')
    page.wait_for_selector('.stream-banner.warn', timeout=8000)
    check('websocket close shows reconnecting banner', 'Reconnecting' in page.locator('.stream-banner').inner_text(), page.locator('.stream-banner').inner_text())
    check('send disabled while disconnected', page.locator('button.send-btn').is_disabled())
    page.screenshot(path='shots/12-console-reconnecting-light.png')
    page.wait_for_selector('.stream-pill:has-text("Live")', timeout=20000)
    new_sock=page.evaluate('window.__mallardSockets.length')
    check('websocket reconnects after drop', page.locator('.stream-pill:has-text("Live")').count()==1 and new_sock>sock_count, (sock_count,new_sock))
    inp.click(); inp.type(f'say reconnected-{token}', delay=10); page.keyboard.press('Control+Enter')
    page.wait_for_selector(f'.log-row:has-text("reconnected-{token}")', timeout=10000)
    check('commands work after reconnect and live stream resyncs', True)

    # theme dark
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(0.5)
    check('theme toggles to dark', page.evaluate('document.documentElement.dataset.theme')=='dark')
    page.screenshot(path='shots/13-console-dark.png')
    page.reload(wait_until='networkidle'); page.wait_for_selector('.log-row', timeout=10000); time.sleep(1)
    check('dark theme persists after reload', page.evaluate('document.documentElement.dataset.theme')=='dark')

    # autocomplete dark screenshot
    inp=page.locator('input.cmd-input'); inp.click(); inp.type('ga', delay=30); time.sleep(0.4)
    page.screenshot(path='shots/14-console-autocomplete-dark.png')
    inp.fill(''); inp.click()

    # palette
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette', timeout=4000)
    check('Ctrl+K opens command palette', page.locator('.palette[role=dialog]').count()==1)
    page.screenshot(path='shots/15-palette-overview-dark.png')
    pal=page.locator('.palette-search input')
    pal.fill('lag 15m'); time.sleep(0.4)
    first=page.locator('.palette-row').first.inner_text()
    check('palette lag 15m offers timeline action', '15m' in first and 'timeline' in first.lower(), first)
    page.screenshot(path='shots/16-palette-lag-dark.png')
    page.keyboard.press('Enter'); page.wait_for_url('**/performance?range=15m', timeout=6000)
    page.wait_for_selector('.retained-section', timeout=8000); time.sleep(1)
    check('palette lag 15m navigates to Performance 15m range', page.locator('.range-tab.active:has-text("15m")').count()==1)
    page.screenshot(path='shots/17-overview-dark-15m.png')

    # palette console survival
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette'); page.locator('.palette-search input').fill('console survival'); time.sleep(0.3)
    page.keyboard.press('Enter'); page.wait_for_url('**/console**', timeout=6000); page.wait_for_selector('.log-row', timeout=10000)
    check('palette console survival opens console', page.url.endswith(f'/servers/{SID}/console'))

    # palette player Alex
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette'); page.locator('.palette-search input').fill('player Alex'); time.sleep(0.7)
    first=page.locator('.palette-row').first.inner_text()
    check('palette player Alex finds live player', 'Alex' in first, first)
    page.keyboard.press('Enter'); page.wait_for_url('**/overview?player=Alex', timeout=6000)
    page.wait_for_selector('.player-detail', timeout=5000)
    check('palette player opens player detail in overview', 'Alex' in page.locator('.player-detail').inner_text())
    page.screenshot(path='shots/18-overview-player-dark.png')

    # palette restart confirmation
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette'); page.locator('.palette-search input').fill('restart'); time.sleep(0.4)
    first=page.locator('.palette-row').first.inner_text()
    check('palette restart targets active server', 'Restart Survival' in first, first)
    page.keyboard.press('Enter'); page.wait_for_selector('.dialog[role=alertdialog]', timeout=4000); time.sleep(0.4)
    dlg=page.locator('.dialog').inner_text()
    check('restart confirmation shows target and affected players', 'Restart Survival?' in dlg and ('1 player online' in dlg or '2 players online' in dlg) and 'Alex' in dlg, dlg)
    page.screenshot(path='shots/19-confirm-restart-dark.png')
    page.click('.dialog button:has-text("Cancel")'); time.sleep(0.3)
    check('cancel closes confirmation', page.locator('.dialog').count()==0)

    # palette backup now offers the wired backup action
    page.keyboard.press('Control+k'); page.wait_for_selector('.palette'); page.locator('.palette-search input').fill('backup now'); time.sleep(0.4)
    first=page.locator('.palette-row').first.inner_text()
    check('palette backup now offers real backup action', 'Run backup now' in first and 'confirm' in first, first)
    page.keyboard.press('Escape'); time.sleep(0.3)
    check('Escape closes palette', page.locator('.palette').count()==0)

    # about dialog
    page.click('button.nav-item:has-text("About & licenses")'); page.wait_for_selector('.about', timeout=3000)
    about=page.locator('.about').inner_text()
    check('About credits Crafty and GPLv3', 'Crafty Controller 4' in about and 'GPLv3' in about and 'Crafty Controller 4.11.1' in about, about[:120])
    page.keyboard.press('Escape'); time.sleep(0.2)

    # ---- mobile
    page.set_viewport_size({'width':390,'height':844}); time.sleep(0.5)
    page.goto(base+f'/mallard/servers/{SID}/overview', wait_until='networkidle'); page.wait_for_selector('text=Performance timeline'); time.sleep(1.5)
    page.screenshot(path='shots/20-mobile-overview-dark.png')
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})')
    check('mobile overview has no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    page.click('button[aria-label="Open navigation"]'); time.sleep(0.4)
    check('mobile nav drawer opens', page.locator('.sidebar.open').count()==1)
    page.screenshot(path='shots/21-mobile-nav-dark.png')
    page.click('.sidebar.open button.nav-item:has-text("Console")'); page.wait_for_url('**/console**'); page.wait_for_selector('.log-row', timeout=10000); time.sleep(1.2)
    page.screenshot(path='shots/22-mobile-console-dark.png')
    sw=page.evaluate('({sw:document.documentElement.scrollWidth, iw:window.innerWidth})')
    check('mobile console has no page horizontal overflow', sw['sw']<=sw['iw']+1, sw)
    inp=page.locator('input.cmd-input'); inp.click(); inp.type('ga', delay=30); time.sleep(0.5)
    page.screenshot(path='shots/23-mobile-console-autocomplete-dark.png')
    check('mobile autocomplete popup visible', page.locator('.suggest-popup').is_visible())
    inp.fill(''); inp.click(); page.keyboard.press('Escape')
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(0.4)
    page.screenshot(path='shots/24-mobile-console-light.png')
    page.goto(base+f'/mallard/servers/{SID}/overview', wait_until='networkidle'); page.wait_for_selector('text=Performance timeline'); time.sleep(1.2)
    page.screenshot(path='shots/25-mobile-overview-light.png')
    page.click('button[aria-label="Toggle color theme"]'); time.sleep(0.2)

    check('no unexpected console/page errors for admin', len(console_errors)==0, console_errors[:5])
    ctx.close()

    # ---- viewer role isolation
    vctx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True)
    vpage=vctx.new_page()
    vpage.goto(base+'/mallard/', wait_until='networkidle')
    vpage.fill('input[name=username]', 'viewer'); vpage.fill('input[name=password]', 'ViewerPass!123'); vpage.click('button[type=submit]')
    vpage.wait_for_url('**/overview**', timeout=15000); vpage.wait_for_selector('text=Performance timeline', timeout=10000); time.sleep(1)
    check('viewer sees server overview', vpage.locator('h1:has-text("Survival")').count()==1)
    check('viewer sees read-only permission note', 'View only' in vpage.locator('.lock-note').inner_text())
    vpage.click('button.nav-item:has-text("Console")'); vpage.wait_for_url('**/console**'); time.sleep(1.5)
    vpage.wait_for_selector('.readonly-banner', timeout=8000)
    check('viewer console is read-only', 'Read-only console' in vpage.locator('.readonly-banner').inner_text())
    check('viewer console shows snapshot mode no live stream', 'Snapshot view' in vpage.locator('.stream-banner').inner_text(), vpage.locator('.stream-banner').inner_text())
    check('viewer console input disabled', vpage.locator('input.cmd-input').is_disabled())
    check('viewer console sees real logs snapshot', vpage.locator('.log-row').count()>0)
    vpage.screenshot(path='shots/26-viewer-console-light.png')
    vtoken=[c['value'] for c in vctx.cookies() if c['name']=='token'][0]
    r=vctx.request.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', data=json.dumps({'command':'list'}), headers={'Content-Type':'application/json','Cookie':f'token={vtoken}'})
    check('backend rejects viewer console execute 403', r.status==403 and r.json().get('error')=='NOT_AUTHORIZED', (r.status, r.text()[:80]))
    r=vctx.request.post(base+f'/api/v3/mallard/servers/{SID}/actions/stop_server', headers={'Cookie':f'token={vtoken}'})
    check('backend rejects viewer server action 403', r.status==403, r.status)
    r=vctx.request.get(base+f'/api/v3/mallard/servers/00000000-0000-0000-0000-000000000000/overview', headers={'Cookie':f'token={vtoken}'})
    check('backend rejects viewer unknown server 403', r.status==403, r.status)
    ws_code=vpage.evaluate("() => new Promise(res => { const ws = new WebSocket(location.origin.replace('https','wss') + '/ws/mallard?server_id=%s'); ws.onclose = e => res(e.code); ws.onerror = () => {}; setTimeout(() => res('timeout'), 5000); })" % SID)
    check('backend closes viewer live socket with 1008', ws_code==1008, ws_code)
    vctx.close()

    # ---- outsider no roles
    octx=browser.new_context(bypass_csp=True, viewport={'width':1440,'height':900}, ignore_https_errors=True)
    opage=octx.new_page()
    opage.goto(base+'/mallard/', wait_until='networkidle')
    opage.fill('input[name=username]', 'outsider'); opage.fill('input[name=password]', 'OutsiderPass!123'); opage.click('button[type=submit]')
    opage.wait_for_selector('text=No servers assigned yet', timeout=10000); time.sleep(0.5)
    check('outsider sees honest empty state', opage.locator('h1:has-text("No servers assigned yet")').count()==1)
    opage.screenshot(path='shots/27-outsider-empty-light.png')
    otoken=[c['value'] for c in octx.cookies() if c['name']=='token'][0]
    r=octx.request.get(base+f'/api/v3/mallard/servers/{SID}/overview', headers={'Cookie':f'token={otoken}'})
    check('outsider backend overview 403', r.status==403, r.status)
    r=octx.request.get(base+'/api/v3/mallard/me', headers={'Cookie':f'token={otoken}'})
    check('outsider me returns zero servers', r.status==200 and r.json()['data']['servers']==[], r.text()[:100])
    octx.close()

    # ---- unauth API
    anon=browser.new_context(bypass_csp=True, ignore_https_errors=True)
    r=anon.request.get(base+f'/api/v3/mallard/servers/{SID}/overview')
    check('unauthenticated overview rejected 403', r.status==403, r.status)
    r=anon.request.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', data=json.dumps({'command':'list'}), headers={'Content-Type':'application/json'})
    check('unauthenticated execute rejected 403', r.status==403, r.status)
    r=anon.request.get(base+'/mallard/')
    check('Mallard SPA served by same backend origin', r.status==200 and 'text/html' in r.headers.get('content-type',''), (r.status, r.headers.get('content-type')))
    r=anon.request.get(base+'/', max_redirects=0)
    check('root redirects to /mallard/', r.status in (301,302) and r.headers.get('location')=='/mallard/', (r.status, r.headers.get('location')))
    for legacy_path in ['/panel/dashboard','/login','/server/step1','/status']:
        r=anon.request.get(base+legacy_path, max_redirects=0)
        check(f'legacy Crafty route removed: {legacy_path}', r.status==404, r.status)
    anon.close()
    browser.close()

# admin API validation using requests session
s=requests.Session(); s.verify=False
s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
for payload, expect, name in [
    ({'command':''}, 400, 'empty command rejected 400'),
    ({'command':'say a\nsay b'}, 400, 'multiline command rejected 400'),
    ({'command':'x'*600}, 400, 'overlong command rejected 400'),
    ({'command':123}, 400, 'non-string command rejected 400'),
]:
    r=s.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', json=payload)
    check(name, r.status_code==expect, (r.status_code, r.text[:70]))
r=s.post(base+f'/api/v3/mallard/servers/{SID}/actions/eula', json={})
check('action endpoint whitelist rejects unknown action', r.status_code==404, r.status_code)
r=s.post(base+f'/api/v3/mallard/servers/{SID}/actions/clone_server', json={})
check('action endpoint rejects clone_server', r.status_code==404, r.status_code)
r=s.post(base+f'/api/v3/mallard/servers/{SID}/console/execute', json={'command':'/list'})
check('leading slash normalized and accepted', r.status_code==200, (r.status_code, r.text[:80]))

fails=[r for r in results if not r[1]]
print(f'\nTOTAL {len(results)} PASS {len(results)-len(fails)} FAIL {len(fails)}')
for f in fails: print('FAILED:', f[0], f[2])
