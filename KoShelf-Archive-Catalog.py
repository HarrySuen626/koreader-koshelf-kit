from collections import defaultdict
import KoShelf_Archive_Device_Notes as device_notes
from KoShelf_Archive_Config import BOOKS,CALIBRE,PHONE,OVERLAY,MAIN_DATA,provenance,key
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import argparse, functools, hashlib, http.client, json, os, shutil, sqlite3, subprocess, threading, time

ROOT = Path(__file__).resolve().parent
FORMATS = {v:i for i,v in enumerate(('epub','kepub','azw3','mobi','pdf','fb2','txt'))}
HOP = {'connection','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','transfer-encoding','upgrade','proxy-connection'}
RECORD = """status <> 'unknown' OR ifnull(progress_percentage,0)>0 OR
  ifnull(last_open_at,'')<>'' OR ifnull(total_reading_time_sec,0)>0 OR
  rating IS NOT NULL OR ifnull(review_note,'')<>'' OR
  annotation_count>0 OR bookmark_count>0 OR highlight_count>0"""

def readonly(f):
    return sqlite3.connect(f.as_uri()+'?mode=ro', uri=True, timeout=2)

@functools.lru_cache(maxsize=256)
def hash_file(path, size, modified):
    with open(path,'rb') as src:
        s=hashlib.file_digest(src,'sha256').digest()
        end=os.fstat(src.fileno())
    return s if (end.st_size,end.st_mtime_ns)==(size,modified) else None

def suppress(ids, db, calibre):
    with readonly(calibre/'metadata.db') as c:
        catalogue={os.path.normcase(os.path.normpath(path)) for path, in c.execute('SELECT path FROM books')}
    with readonly(db) as c:
        rows=[r for r in c.execute(f"""SELECT i.id,i.file_path,i.format,({RECORD}), f.book_size_bytes
            FROM library_items i LEFT JOIN library_item_fingerprints f ON f.item_id=i.id
            WHERE i.is_archived=0 AND i.document_state='present' AND i.content_type='book'""") if r[0] in ids]
        known_kindle = device_notes.matching_kindle_records(c, ROOT)
    rows=[(i,p,f,rec or i in known_kindle,size) for i,p,f,rec,size in rows]
    parent={i:i for i,*_ in rows}
    def find(i):
        while i!=parent[i]:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    def union(a,b):
        parent[find(a)]=find(b)
    formats=defaultdict(list)
    source={}
    origins=provenance()
    for i,p,f,rec,size in rows:
        origin=origins.get(key(p),{})
        folder=origin.get('calibre')
        source[i]='sync' if origin.get('phone') else 'calibre'
        if folder and folder in catalogue: formats[folder].append(i)
    for group in formats.values():
        for i in group[1:]: union(group[0],i)
    components=defaultdict(list)
    for i,p,f,rec,size in rows:
        components[find(i)].append((i,f,rec))
    hide=set()
    for group in components.values():
        if len(group)<2: continue
        # Never hide any entry with its own reading data.
        keep={i for i,f,rec in group if rec}
        if not keep:
            keep={min(group,key=lambda r:(source.get(r[0])!='sync',FORMATS.get(r[1],90),r[0]))[0]}
        hide.update(i for i,f,rec in group if i not in keep)
    return hide

from KoShelf_Reader_Keys import ASSET, patch_asset

class Handler(BaseHTTPRequestHandler):
    # Keep the public connection HTTP/1.0 framed so SSE can stream without transfer-encoding.
    def do_HEAD(self): self.forward()
    def do_GET(self): self.forward()
    def log_message(self,fmt,*args): pass
    def forward(self):
        target=urlsplit(self.path)
        if not self.path.startswith('/') or target.netloc or target.scheme:
            return self.send_error(400)
        if device_notes.handle(self,target,ROOT): return
        books=(self.command=='GET' and target.path=='/api/items'
            and parse_qs(target.query).get('scope')==['books']
            and parse_qs(target.query).get('all_formats')!=['1'])
        reader_asset=(self.command=='GET' and target.path==ASSET)
        stripped=set(HOP)
        stripped.update(v.strip().lower() for v in self.headers.get('Connection','').split(','))
        if books or reader_asset: stripped.update(('accept-encoding','if-none-match','if-modified-since','range'))
        headers={k:v for k,v in self.headers.items() if k.lower() not in stripped}
        if books or reader_asset: headers['Accept-Encoding']='identity'
        upstream=http.client.HTTPConnection('127.0.0.1', self.server.backend, timeout=130)
        started=False
        try:
            upstream.request(self.command,self.path,headers=headers)
            r=upstream.getresponse()
            body=None
            skipped=set(HOP)
            skipped.update(v.strip().lower() for v in r.getheader('Connection','').split(','))
            if books and r.status==200 and r.getheader('Content-Type','').startswith('application/json') and r.getheader('Content-Encoding','identity')=='identity':
                body=r.read()
                try:
                    x=json.loads(body)
                    items=x['data']['items']
                    resolved=device_notes.kindle_complete_ids(self.server.data/'library.sqlite',ROOT)
                    for it in items:
                        if it['id'] in resolved: it['status']='complete'
                    hide=suppress({it['id'] for it in items},self.server.data/'library.sqlite',self.server.calibre)
                    x['data']['items']=[it for it in items if it['id'] not in hide]
                    body=json.dumps(x,ensure_ascii=False,separators=(',',':')).encode('utf-8')
                except (OSError,sqlite3.Error,KeyError,TypeError,ValueError) as exc:
                    print('Catalog filter bypass:',exc,flush=True)
                skipped.update(('content-length','etag','cache-control','last-modified'))
            if reader_asset and r.status==200 and r.getheader('Content-Encoding','identity')=='identity':
                body=r.read()
                body=patch_asset(body) or body
                skipped.update(('content-length','etag','cache-control','last-modified'))
            self.send_response_only(r.status,r.reason)
            for k,v in r.getheaders():
                if k.lower() not in skipped: self.send_header(k,v)
            if body is not None:
                self.send_header('Content-Length',str(len(body)))
                self.send_header('Cache-Control','no-store')
            self.end_headers()
            started=True
            if self.command!='HEAD':
                if body is not None:
                    self.wfile.write(body)
                else:
                    while b:=r.read1(65536):
                        self.wfile.write(b)
        except (BrokenPipeError,ConnectionResetError): pass
        except (OSError,http.client.HTTPException):
            if not started: self.send_error(502,'KoShelf backend unavailable')
        finally:
            upstream.close()

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--port',type=int,default=18767)
    ap.add_argument('--backend',type=int,default=18787)
    ap.add_argument('--data',default=MAIN_DATA)
    ap.add_argument('--kindle-port',type=int,default=18768)
    a=ap.parse_args()
    calibre=CALIBRE
    if not (calibre/'metadata.db').is_file() or not BOOKS.is_dir(): raise RuntimeError('Independent archive snapshot missing')
    data=ROOT/a.data
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('KOSHELF_')}
    s=ThreadingHTTPServer(('127.0.0.1',a.port),Handler,bind_and_activate=False)
    s.server_bind()
    s.backend,s.data,s.calibre=a.backend,data,calibre
    with open(ROOT/f'KoShelf-Catalog-{a.port}.log','ab',buffering=0) as log:
        p=subprocess.Popen([str(ROOT/'app'/'koshelf.exe'),'serve','--bind-address','127.0.0.1',
            '--port',str(a.backend),'--library-path',str(BOOKS),
            '--docsettings-path',str(PHONE),
            '--hashdocsettings-path',str(OVERLAY),'--data-path',str(data),
            '--include-unread','--archive-enabled','false'],cwd=ROOT,env=env,stdout=log,stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(120):
                if p.poll() is not None: raise RuntimeError('KoShelf exited during startup')
                try:
                    from contextlib import closing
                    with closing(http.client.HTTPConnection('127.0.0.1',a.backend,timeout=0.7)) as c:
                        c.request('GET','/')
                        if c.getresponse().status==200: break
                except OSError: pass
                time.sleep(0.25)
            else: raise RuntimeError('KoShelf did not start')
            s.server_activate()
            threading.Thread(target=lambda:(p.wait(),s.shutdown()),daemon=True).start()
            device_notes.launch_kindle_watch(ROOT,calibre,port=a.kindle_port)
            s.serve_forever()
        finally:
            s.server_close()
            if p.poll() is None: p.terminate()
            p.wait(timeout=5)

if __name__=='__main__': main()

