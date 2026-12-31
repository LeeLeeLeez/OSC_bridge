"""Local DLM3024 bridge. One owner, fixed read-only requests."""
import struct
import base64, io, json, os, subprocess, threading, time, webbrowser, zipfile, sys
from datetime import datetime
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
HOST = '127.0.0.1'
PORT = 19324
URL = f'http://{HOST}:{PORT}'
PS = Path(os.environ['SystemRoot'])/'SysWOW64/WindowsPowerShell/v1.0/powershell.exe'
code = base64.b64encode((ROOT/'usb.ps1').read_text('utf-8-sig').encode('utf-16le')).decode()
lock = threading.Lock()
worker = frame = None
enabled = True
last = frame_time = 0

def release():
    global worker, frame
    frame = None
    if worker:
        p, worker = worker, None
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()

def request(op):
    global worker, frame, frame_time, last
    with lock:
        if not enabled:
            raise RuntimeError('released')
        last = time.monotonic()
        if op == 'image' and frame and last-frame_time < .45:
            return frame
        if worker is None:
            worker = subprocess.Popen([PS,'-NoProfile','-NonInteractive','-EncodedCommand',code],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
        timer = None if op=="all" else threading.Timer(25,worker.kill)
        if timer: timer.start()
        try:
            worker.stdin.write((op+'\n').encode())
            worker.stdin.flush()
            meta = json.loads(worker.stdout.readline(4096))
            if 'error' in meta:
                raise RuntimeError(meta['error'])
            data = worker.stdout.read(meta['bytes'])
            if len(data)!=meta['bytes']:
                raise RuntimeError('incomplete')
            meta['read_at']=datetime.now().astimezone().isoformat(timespec='milliseconds')
            if op=='image':
                if not data.startswith((b'\x89PNG',b'BM',b'\xff\xd8')):
                    raise RuntimeError('unsupported image')
                frame = (meta,data)
                frame_time=time.monotonic()
            if op=='wave':
                expected=min(int(meta['END'])+1,int(meta['LENGTH']))-int(meta['START'])
                if len(data)!=expected*(2 if meta['FORMAT']=='WORD' else 1):
                    raise RuntimeError('record length changed')
            return meta,data
        except Exception:
            release()
            raise
        finally:
            if timer: timer.cancel()

def decode_channels(meta, payload):
    """Decode DLM ALL common header and zero-based trace blocks, never switch TRACE."""
    channels = {int(c['TRACE']): c for c in meta['channels']}
    if meta.get('packet') == 'FULL':
        expected = int(meta['LENGTH'])*len(channels)*(2 if meta['FORMAT']=='WORD' else 1)
        if not channels or len(payload)!=expected or meta['restoredTrace']!=meta['originalTrace']:
            raise ValueError('incomplete transfer or unconfirmed restoration')
        return meta,payload
    if meta.get('packet') != 'ALL':
        ch = channels[int(meta['TRACE'])]
        ch.update(RANGE=meta['RANGE'], OFFSET=meta['OFFSET'])
        size = 2 if meta['FORMAT']=='WORD' else 1
        expected = min(int(meta['END'])+1,int(meta['LENGTH']))-int(meta['START'])
        if len(payload) != expected*size:
            raise ValueError('record length changed')
        return meta,payload
    count,acq = struct.unpack_from('<HQ',payload)
    pos,blocks = 10,{}
    for _ in range(count):
        index,points = struct.unpack_from('<I8xI',payload,pos)
        pos += 16
        end = pos + points*2
        if end > len(payload) or index+1 in blocks:
            raise ValueError('invalid trace packet')
        if index+1 in channels:
            blocks[index+1] = payload[pos:end]
        pos = end
    if pos!=len(payload) or set(blocks)!=set(channels) or len(set(map(len,blocks.values())))!=1:
        raise ValueError('channel packet mismatch')
    points=len(next(iter(blocks.values())))//2
    if points<2:
        raise ValueError('empty channel record')
    data=b''.join(blocks[ch] for ch in channels)
    meta.update(FORMAT='WORD', BYTEORDER='LSBF', acquisition=str(acq),
                START=0, END=points-1, points=points, bytes=len(data), RECORD=0)
    return meta,data

def save_snapshot(payload, view):
    """Build from the trusted local viewer only. Never accept HTML or paths from clients."""
    import uuid
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        if z.namelist()!=['wave.bin','metadata.json'] or any(
                i.compress_type!=zipfile.ZIP_STORED or i.file_size!=i.compress_size
                for i in z.infolist()) or z.getinfo('metadata.json').file_size>65536:
            raise ValueError('expected OSC Bridge ZIP')
        meta=json.loads(z.read('metadata.json'))
        if meta['bytes']!=z.getinfo('wave.bin').file_size or z.testzip():
            raise ValueError('invalid waveform')
    if not isinstance(view,dict) or len(json.dumps(view))>4096:
        raise ValueError('invalid view')
    stamp=datetime.now()
    name='OSC_'+stamp.strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]+'.html'
    folder=ROOT/'snapshots'
    folder.mkdir(exist_ok=True)
    out=folder/name
    html=(ROOT/'index.html').read_text('utf-8-sig')
    css=(ROOT/'oink-ui.css').read_text('utf-8-sig')
    license_text=(ROOT/'LICENSE.oink-ui').read_text('utf-8-sig')
    html=html.replace('<link rel="stylesheet" href="oink-ui.css">',
                      '<style>/*'+license_text+'*/'+css+'</style>')
    anchor='<!-- OSC_RECORD -->'
    if html.count(anchor)!=1:
        raise ValueError('missing offline template marker')
    before,after=html.split(anchor)
    state=base64.b64encode(json.dumps(view,allow_nan=False).encode()).decode()
    with out.open('xb') as f:
        f.write(before.encode())
        f.write(f'<script type="application/octet-stream" id="record" data-view="{state}">'.encode())
        f.write(base64.b64encode(payload))
        f.write(b'</script>')
        f.write(after.encode())
    return dict(uri=out.as_uri(),label='波形快照 '+stamp.strftime('%Y-%m-%d %H:%M:%S'))

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,body,mime='application/json',status=200,**headers):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        for key,value in headers.items():
            self.send_header(key,value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host')!=f'{HOST}:{PORT}' or self.headers.get('Sec-Fetch-Site')=='cross-site':
            return self.send_error(403)
        page=self.path.split('?')[0]
        try:
            if self.command=='POST':
                if page=='/snapshot':
                    if self.headers.get('X-Bridge')!='1' or self.headers.get('Origin')!=f'http://{HOST}:{PORT}':
                        return self.send_error(403)
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=201000000:
                        return self.send_error(413)
                    view=json.loads(self.headers['X-View'])
                    self.connection.settimeout(30)
                    return self.reply(json.dumps(save_snapshot(self.rfile.read(length),view)).encode())
                if self.headers.get('X-Bridge')!='1' or page not in ['/release','/connect','/exit']:
                    return self.send_error(403)
                global enabled
                with lock:
                    enabled=page=='/connect'
                    if not enabled:
                        release()
                if page=='/exit':
                    threading.Thread(target=self.server.shutdown).start()
                return self.reply(b'{}')
            if page in ['/','/oink-ui.css']:
                name,mime=('index.html','text/html; charset=utf-8') if page=='/' else ('oink-ui.css','text/css')
                return self.reply((ROOT/name).read_bytes(),mime)
            if page=='/version':
                return self.reply(b'{"channels":4,"snapshots":1,"fullTraces":1}')
            if page=='/info':
                return self.reply(json.dumps(request('info')[0]).encode())
            if page=='/screen':
                m,data=request('image')
                mime='image/png' if data.startswith(b'\x89PNG') else 'image/bmp' if data.startswith(b'BM') else 'image/jpeg'
                return self.reply(data,mime,**{'X-Read-At':m['read_at'],'X-Device':m['device']})
            if page in ('/wave.zip','/channels.zip'):
                if page=='/channels.zip':
                    m,data=decode_channels(*request('all'))
                else:
                    m,data=request('wave')
                buf=io.BytesIO()
                with zipfile.ZipFile(buf,'w') as z:
                    z.writestr('wave.bin',data)
                    z.writestr('metadata.json',json.dumps(m,indent=2))
                return self.reply(buf.getvalue(),'application/zip')
            self.send_error(404)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
            pass
        except Exception as exc:
            self.reply(json.dumps({'error':str(exc)}).encode(),status=503)

    do_POST=do_GET

class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    def service_actions(self):
        if worker and time.monotonic()-last>30 and lock.acquire(False):
            try:
                if time.monotonic()-last>30:
                    release()
            finally:
                lock.release()

if __name__=='__main__':
    try:
        server=Server((HOST,PORT),Handler)
    except OSError:
        import urllib.request as client
        import urllib.error
        if b'OSC Bridge' not in client.urlopen(URL,timeout=3).read(512):
            raise RuntimeError('unexpected server')
        try:
            version=json.load(client.urlopen(URL+'/version',timeout=3))
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            version={}
        if not version.get('fullTraces'):
            client.urlopen(client.Request(URL+'/exit',data=b'',headers={'X-Bridge':'1'}),timeout=30).close()
            time.sleep(1)
            server=Server((HOST,PORT),Handler)
        else:
            client.urlopen(client.Request(URL+'/connect',data=b'',headers={'X-Bridge':'1'}),timeout=5).close()
            if '--silent' not in sys.argv:
                webbrowser.open(URL)
            sys.exit()
    if '--silent' not in sys.argv:
        webbrowser.open(URL)
    try:
        server.serve_forever()
    finally:
        with lock:
            release()
        server.server_close()

