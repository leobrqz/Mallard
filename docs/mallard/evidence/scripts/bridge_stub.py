"""Local test double for the optional Mallard Bridge protocol. Test-only."""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
TOKEN='test-token'
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        body=json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.headers.get('Authorization') != f'Bearer {TOKEN}':
            return self._send(401, {'error':'unauthorized'})
        u=urlparse(self.path); q=parse_qs(u.query)
        if u.path=='/health': return self._send(200, {'status':'ok','version':'1'})
        if u.path=='/catalog':
            return self._send(200, {'commands':[
                {'name':'bridgecmd','syntax':'/bridgecmd <target>','summary':'Paper plugin command reported by the test bridge','args':[{'name':'target','kind':'players','required':True}]},
                {'name':'pluginfo','syntax':'/pluginfo','summary':'Plugin info command from the test bridge','args':[]}
            ]})
        if u.path=='/suggest':
            line=q.get('line',[''])[0]; cursor=int(q.get('cursor',['0'])[0] or 0)
            if 'slowword' in line:
                time.sleep(1.2)
            text=line[:cursor]
            if text.startswith('plug'):
                sugs=[{'value':'pluginfo','detail':'Plugin info (bridge)'},{'value':'pluginreload','detail':'Reload plugins (bridge)'}]
            elif text.startswith('bridgecmd'):
                sugs=[{'value':'Steve','detail':'Live argument from bridge'},{'value':'Alex','detail':'Live argument from bridge'}]
            elif text.startswith('minecraft:gamemode '):
                sugs=[{'value':'survival','detail':'Bridge: survival mode'}]
            else:
                sugs=[]
            return self._send(200, {'suggestions':sugs})
        return self._send(404, {'error':'not found'})
if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1', 8765), H).serve_forever()
