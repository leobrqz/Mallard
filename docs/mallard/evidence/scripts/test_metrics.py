import json, requests, urllib3
urllib3.disable_warnings()
base='https://127.0.0.1:8443'; creds=json.load(open('crafty/app/config/default-creds.txt')); SID='6063880d-1ff5-4616-95ac-601fd7c190da'
out={}
s=requests.Session(); s.verify=False; s.post(base+'/api/v2/auth/login/', json={'username':'admin','password':creds['password']})
for name,path in [('panel','/metrics/'),('host','/metrics/host/'),('server',f'/metrics/servers/{SID}/')]:
    r=s.get(base+path); text=r.text
    out[name]={'status':r.status_code,'content_type':r.headers.get('content-type'),'bytes':len(text),'sample':[ln for ln in text.splitlines() if ln and not ln.startswith('#')][:4]}
    print(name, out[name]['status'], out[name]['content_type'], out[name]['bytes'], out[name]['sample'][:2])
# viewer isolation
v=requests.Session(); v.verify=False; v.post(base+'/api/v2/auth/login/', json={'username':'viewer','password':'ViewerPass!123'})
for name,path in [('viewer_panel','/metrics/'),('viewer_host','/metrics/host/'),('viewer_server',f'/metrics/servers/{SID}/')]:
    r=v.get(base+path); out[name]={'status':r.status_code}; print(name,r.status_code)
open('metrics.out','w').write(json.dumps(out,indent=2))
