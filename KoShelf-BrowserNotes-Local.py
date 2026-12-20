from collections import Counter
from contextlib import closing
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import datetime, hashlib, hmac, http.client, json, os, re, secrets, sqlite3, uuid
from http.cookies import SimpleCookie, CookieError

HOME=Path(__file__).resolve().parent
ASSETS=HOME/'Browser-Annotation-Production-Stage'
from KoShelf_Archive_Config import BOOKS,CALIBRE,MAIN_DATA,STATE
DATA=HOME/MAIN_DATA
STORE=STATE/'Desktop-Notes'
DB=STORE/'desktop-notes.sqlite'
PORT=18786
BACKEND=18767
MAX_REQUEST=20000
BASE='/api/local-annotations/items/'
ID=re.compile(r'[A-Za-z0-9_-]{1,160}\Z')
DIGEST=re.compile(r'[a-f0-9]{64}\Z')
COLOR=re.compile(r'#[0-9a-fA-F]{6}\Z')
DEFAULT_COLOR='#fde047'
CFI=re.compile(r'epubcfi\([^\x00-\x1f\x7f]{1,1490}\)\Z')
ASSET='/core/js/ReaderRoute-BpUelC2D.js'
SANDBOX={'/core/js/paginator-DS-rspdh.js','/core/js/fixed-layout-neXwLekV.js'}
HOP={'connection','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','transfer-encoding','upgrade','proxy-connection'}
PROXY={'forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-port','x-forwarded-prefix','x-forwarded-proto','x-real-ip','via'}
from KoShelf_Reader_Keys import patch_asset
from KoShelf_Archive_Theme import index as theme_catalog

def setup():
    STORE.mkdir(exist_ok=True,parents=True)
    with sqlite3.connect(DB) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute("""CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY, book_id TEXT NOT NULL, digest TEXT NOT NULL,
            cfi TEXT NOT NULL, quote TEXT NOT NULL, note TEXT NOT NULL, color TEXT NOT NULL DEFAULT '#fde047', created_at TEXT NOT NULL,
            UNIQUE(book_id,digest,id))""")
        c.execute('BEGIN IMMEDIATE')
        columns={row[1] for row in c.execute('PRAGMA table_info(notes)')}
        if 'color' not in columns:
            c.execute("ALTER TABLE notes ADD COLUMN color TEXT NOT NULL DEFAULT '#fde047'")
        c.execute('CREATE INDEX IF NOT EXISTS notes_lookup ON notes(book_id,digest,created_at)')

@lru_cache(maxsize=64)
def hash_book(path,size,modified):
    with open(path,'rb') as f:
        digest=hashlib.file_digest(f,'sha256').hexdigest()
        st=os.fstat(f.fileno())
    if (st.st_size,st.st_mtime_ns)!=(size,modified):raise OSError('Book changed')
    return digest

def edition(book_id):
    path=DATA/'library.sqlite'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as c:
        row=c.execute("SELECT file_path FROM library_items WHERE id=? AND lower(format)='epub' AND is_archived=0 AND document_state='present'",(book_id,)).fetchone()
    if not row:return None
    p=Path(row[0]).resolve(strict=True)
    roots=(BOOKS.resolve(),CALIBRE)
    if not any(p.is_relative_to(r) for r in roots) or p.suffix.lower()!='.epub':return None
    st=p.stat()
    if st.st_size>64*1024*1024 or getattr(st,'st_file_attributes',0)&0x00441000:return None
    return hash_book(p,st.st_size,st.st_mtime_ns)

COLS='id,cfi,quote,note,color,created_at'
def record(row):
    a=dict(zip(COLS.split(','),row))
    a['source']='desktop_web'
    return a

def exact(body,a,b):
    if body.count(a)!=1:raise ValueError('Unsupported locally installed asset')
    return body.replace(a,b,1)

def patch_reader(body):
    if body.count(b'function ksReaderForward(')!=1:
        body=patch_asset(body)
        if body is None:raise ValueError('Unsupported locally installed reader')
    body=exact(body,b's=null,c=null,l=null,u=[];',b's=null,c=null,l=null,ksCleanup=null,u=[];')
    body=exact(body,b'w.addEventListener(\x60load\x60,l),e.appendChild(w)',b'w.addEventListener(\x60load\x60,l),K===\x60epub\x60&&(ksCleanup=ksLocalAttach(w,h,S)),e.appendChild(w)')
    body=exact(body,b'n=!0,ce.current=null,s?.detach()',b'n=!0,ksCleanup?.(),ce.current=null,s?.detach()')
    return b'import{attachLocalNotes as ksLocalAttach}from"/core/js/ks-local-notes.mjs";\n'+body

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def site(self):
        hosts=self.headers.get_all('Host') or []
        return hosts==[f'127.0.0.1:{PORT}'] and not any(k in self.headers for k in PROXY)
    def known_origin(self):
        origins=self.headers.get_all('Origin') or []
        return self.site() and origins==[f'http://127.0.0.1:{PORT}'] and self.headers.get('Sec-Fetch-Site','same-origin')=='same-origin'
    def output(self,code,body,typ='application/json; charset=utf-8',extra=None):
        self.send_response_only(code)
        self.send_header('Content-Type',typ)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        if extra:
            for k,v in extra.items():self.send_header(k,v)
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)
    def result(self,code,data,extra=None):
        self.output(code,json.dumps(data,ensure_ascii=False,separators=(',',':')).encode(),extra=extra)
    def deny(self,code):
        self.result(code,{'error':{400:'Bad request',403:'Forbidden',404:'Not found',409:'Edition changed',411:'Length required',413:'Payload too large',415:'JSON required',503:'Unavailable'}[code]})
    def session(self):
        try:
            cookie=SimpleCookie(self.headers.get('Cookie',''))
            s=cookie.get('ks-note-pilot')
            if s and DIGEST.fullmatch(s.value):return s.value
        except CookieError:pass
        return None
    def token(self,sid):
        return hmac.new(self.server.secret,sid.encode('ascii'),'sha256').hexdigest()
    def book_id(self,path):
        val=path[len(BASE):]
        return val if path.startswith(BASE) and ID.fullmatch(val) else None
    def do_HEAD(self):
        if not self.site():return self.deny(403)
        if urlsplit(self.path).path.startswith('/api/local-annotations'):return self.deny(404)
        self.forward()
    def do_GET(self):
        if not self.site():return self.deny(403)
        target=urlsplit(self.path)
        if target.scheme or target.netloc:return self.deny(400)
        path=target.path
        if path=='/api/local-theme-catalog':
            if target.query or self.headers.get('Sec-Fetch-Site','same-origin') not in ('same-origin','none') or ('Origin' in self.headers and not self.known_origin()):
                return self.deny(403)
            try:return self.result(200,theme_catalog(DATA,CALIBRE,DB,edition))
            except (OSError,sqlite3.Error):return self.deny(503)
        if path.startswith('/api/local-annotations'):
            if target.query or self.headers.get('Sec-Fetch-Site','same-origin') not in ('same-origin','none') or ('Origin' in self.headers and not self.known_origin()):
                return self.deny(403)
            book_id=self.book_id(path)
            if not book_id:return self.deny(404)
            try:
                digest=edition(book_id)
                if not digest:return self.deny(404)
                with closing(sqlite3.connect(DB)) as c:
                    rows=[record(r) for r in c.execute(f"SELECT {COLS} FROM notes WHERE book_id=? AND digest=? ORDER BY created_at,id LIMIT 2000",(book_id,digest))]
            except (OSError,sqlite3.Error):return self.deny(503)
            old=self.session();sid=old or secrets.token_hex(32)
            extra=None if old else {'Set-Cookie':f'ks-note-pilot={sid}; HttpOnly; SameSite=Strict; Path=/api/local-annotations/'}
            return self.result(200,{'digest':digest,'token':self.token(sid),'notes':rows},extra)
        if path in ('/core/js/ks-local-notes.mjs','/core/js/ks-local-detail.mjs','/core/css/ks-local-notes.css','/core/js/ks-theme-catalog.mjs','/core/css/ks-theme-catalog.css'):
            leaf=path.rsplit('/',1)[-1]
            return self.output(200,(ASSETS/leaf).read_bytes(),'text/javascript; charset=utf-8' if leaf.endswith('.mjs') else 'text/css; charset=utf-8')
        self.forward()
    def do_POST(self):
        if not self.known_origin():return self.deny(403)
        target=urlsplit(self.path)
        if target.scheme or target.netloc or target.query:return self.deny(400)
        book_id=self.book_id(target.path)
        if not book_id:return self.deny(404)
        sid=self.session();tokens=self.headers.get_all('X-KS-Annotation-Token') or []
        if not sid or len(tokens)!=1 or not DIGEST.fullmatch(tokens[0]) or not hmac.compare_digest(self.token(sid),tokens[0]):return self.deny(403)
        if self.headers.get_content_type()!='application/json' or 'Content-Encoding' in self.headers:return self.deny(415)
        lengths=self.headers.get_all('Content-Length') or []
        if 'Transfer-Encoding' in self.headers or len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit():return self.deny(411)
        if len(lengths[0])>6:return self.deny(413)
        length=int(lengths[0])
        if length>MAX_REQUEST:return self.deny(413)
        if length<2:return self.deny(400)
        try:
            self.connection.settimeout(5)
            raw=self.rfile.read(length)
            if len(raw)!=length:return self.deny(400)
            x=json.loads(raw.decode('utf-8'))
            required={'request_id','digest','cfi','quote','note'}
            if type(x) is not dict or not required<=x.keys() or x.keys()-required-{'color'} or any(type(v) is not str for v in x.values()):return self.deny(400)
            # Older readers still open during migration did not send a color.
            color=x.get('color',DEFAULT_COLOR)
            if not COLOR.fullmatch(color):return self.deny(400)
            x['color']=color.lower()
            if str(uuid.UUID(x['request_id'],version=4))!=x['request_id']:return self.deny(400)
            if not DIGEST.fullmatch(x['digest']) or not CFI.fullmatch(x['cfi']):return self.deny(400)
            for key,limit in (('quote',1000),('note',3000)):
                val=x[key].strip()
                if (key=='quote' and not val) or len(val)>limit or any(ord(c)<32 and c not in '\t\n\r' for c in val):return self.deny(400)
                val.encode('utf-8')
                x[key]=val
            digest=edition(book_id)
            if digest is None:return self.deny(404)
            if digest!=x['digest']:return self.deny(409)
            ts=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')
            with closing(sqlite3.connect(DB,timeout=3)) as c,c:
                c.execute("INSERT INTO notes(id,book_id,digest,cfi,quote,note,color,created_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                          (x['request_id'],book_id,digest,x['cfi'],x['quote'],x['note'],x['color'],ts))
                row=c.execute(f"SELECT {COLS} FROM notes WHERE id=? AND book_id=? AND digest=?",(x['request_id'],book_id,digest)).fetchone()
                if row is None or row[1:5]!=(x['cfi'],x['quote'],x['note'],x['color']):return self.deny(409)
            return self.result(201,record(row))
        except (ValueError,TypeError,RecursionError):return self.deny(400)
        except (OSError,sqlite3.Error):return self.deny(503)
    def forward(self):
        target=urlsplit(self.path)
        if not self.path.startswith('/') or target.netloc or target.scheme:return self.deny(400)
        wants_patch=target.path in ('/',ASSET) or target.path in SANDBOX
        stripped=set(HOP)|{'cookie','origin','x-ks-annotation-token','host'}
        stripped.update(v.strip().lower() for v in self.headers.get('Connection','').split(','))
        if wants_patch:stripped.update(('accept-encoding','if-none-match','if-modified-since','range'))
        headers={k:v for k,v in self.headers.items() if k.lower() not in stripped}
        headers['Host']=f'127.0.0.1:{BACKEND}'
        if wants_patch:headers['Accept-Encoding']='identity'
        started=False
        with closing(http.client.HTTPConnection('127.0.0.1',BACKEND,timeout=40)) as c:
            try:
                c.request(self.command,self.path,headers=headers)
                r=c.getresponse()
                if wants_patch and self.command=='GET':
                    if r.status!=200 or r.getheader('Content-Encoding','identity')!='identity':return self.deny(503)
                    content=r.read()
                    if target.path=='/':
                        content=exact(content,b'</head>',b'<script type="module" src="/core/js/ks-local-detail.mjs"></script><script type="module" src="/core/js/ks-theme-catalog.mjs"></script></head>')
                        security={'X-Frame-Options':'DENY'}
                        for name in ('Content-Security-Policy','Referrer-Policy','Permissions-Policy'):
                            if r.getheader(name):security[name]=r.getheader(name)
                        return self.output(200,content,'text/html; charset=utf-8',security)
                    content=patch_reader(content) if target.path==ASSET else exact(content,b'allow-same-origin allow-scripts',b'allow-same-origin')
                    return self.output(200,content,'text/javascript; charset=utf-8')
                omit=HOP|{v.strip().lower() for v in r.getheader('Connection','').split(',')}
                self.send_response_only(r.status,r.reason)
                for k,v in r.getheaders():
                    if k.lower() not in omit:self.send_header(k,v)
                self.end_headers()
                started=True
                if self.command!='HEAD':
                    while b:=r.read1(65536):self.wfile.write(b)
            except (BrokenPipeError,ConnectionResetError):pass
            except (OSError,ValueError,http.client.HTTPException):
                if not started:self.deny(503)

def main():
    global PORT,BACKEND
    import argparse
    a=argparse.ArgumentParser()
    a.add_argument('--port',type=int,default=18786)
    a.add_argument('--backend',type=int,default=18767)
    a.add_argument('--stage',action='store_true')
    args=a.parse_args()
    PORT,BACKEND=args.port,args.backend
    if not BOOKS.is_dir() or not (CALIBRE/'metadata.db').is_file():raise RuntimeError('Independent archive not ready')
    if args.stage:
        return serve()
    setup()
    return serve()

def serve():
    s=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    s.secret=secrets.token_bytes(32)
    s.serve_forever()

if __name__=='__main__':main()

