from pathlib import Path
from contextlib import closing
import http.client, json, re, sqlite3, os, socket, subprocess, threading, time

from KoShelf_Archive_Config import BOOKS, PHONE, KINDLE, KINDLE_DATA, OVERLAY

DETAIL = '/core/js/LibraryDetailRoute-si-qy0UC.js'
ENDPOINT = '/api/local-device-records/'
HOOK = """function useLocalDeviceNotes(id,revision){const [value,setValue]=Q.useState(null);Q.useEffect(()=>{if(!id)return;const ac=new AbortController();const url=new URL("../../api/local-device-records/"+encodeURIComponent(id),import.meta.url);const read=()=>fetch(url,{signal:ac.signal,cache:"no-store"}).then(r=>r.ok?r.json():Promise.reject()).then(notes=>setValue({id,notes})).catch(()=>{});read();const interval=setInterval(read,15000);return()=>{clearInterval(interval);ac.abort()}},[id,revision]);return value?.id===id?value.notes:null}"""
SWAPS = (
 ('function $n({collection:e})', HOOK+'function $n({collection:e})'),
 ('s=o.displayData,c=s?.item,l=', 's=o.displayData,deviceNotes=useLocalDeviceNotes(e===`books`?r:null,i.data?.revision??s?.item?.metadata_revision),c=s?.item&&deviceNotes?.effective_complete?{...s.item,status:"complete"}:s?.item,l='),
 ('guardedAction:b}),c.content_type===`book`&&(0,$.jsx)(an,','guardedAction:b}),deviceNotes?.source_states?.length>0&&(0,$.jsxs)("section",{"aria-label":"各设备阅读状态",className:"my-4 rounded-lg border border-gray-200 p-4 text-sm dark:border-dark-700",children:[(0,$.jsx)("h2",{className:"mb-2 font-semibold",children:"各设备阅读状态"}),...deviceNotes.source_states.map(x=>(0,$.jsxs)("div",{children:[x.source,"：",({complete:"已读完",reading:"在读",abandoned:"已放弃",unknown:"未标记"})[x.state]??"未标记",Number.isFinite(x.progress)?" · "+Math.round(x.progress*100)+"%":""]},x.source))]}),c.content_type===`book`&&(0,$.jsx)(an,'),

 ('m=s?.highlights??[],h=s?.bookmarks??[]','m=deviceNotes?.highlights??s?.highlights??[],h=deviceNotes?.bookmarks??s?.bookmarks??[]'),
 ('formattedDate:d,readerHref:n,drawerIcon:L','formattedDate:d,readerHref:e.id?.startsWith("kindle:")?void 0:n,drawerIcon:L'),
 ('children:[(0,$.jsx)(Wt,{variant:t,chapter:e.chapter','children:[e.device_origin&&(0,$.jsx)(\x60div\x60,{className:\x60px-5 pt-2 text-xs font-semibold text-gray-600 dark:text-gray-300\x60,children:e.device_origin}),(0,$.jsx)(Wt,{variant:t,chapter:e.chapter'),
)
RECORD = """status <> 'unknown' OR ifnull(progress_percentage,0)>0 OR ifnull(last_open_at,'')<>'' OR
ifnull(total_reading_time_sec,0)>0 OR rating IS NOT NULL OR ifnull(review_note,'')<>'' OR
annotation_count>0 OR bookmark_count>0 OR highlight_count>0"""
def ro(path):return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=2)

def candidate(db, identifier):
    c=ro(db); c.row_factory=sqlite3.Row
    with closing(c):
        item=c.execute("""SELECT i.file_path,i.partial_md5_checksum,i.document_state,i.status,i.progress_percentage,f.metadata_path
        FROM library_items i LEFT JOIN library_item_fingerprints f ON f.item_id=i.id
        WHERE i.id=? AND i.document_state IN ('present','never') AND i.content_type='book'""",(identifier,)).fetchone()
        if not item: return None,[]
        records=[dict(r) for r in c.execute("""SELECT id,annotation_kind,chapter,datetime,datetime_updated,pageno,text,note,pos0,pos1,color,drawer
        FROM library_annotations WHERE item_id=? ORDER BY lua_index""",(identifier,))]
        return dict(item),records

def get_notes(db,kdb,root,identifier):
    main,left=candidate(db,identifier)
    if not main: return None
    try: alternate,right=candidate(kdb,identifier)
    except sqlite3.Error: return None  # Keep stock notes if an expected data store is unavailable.
    both=alternate and main['partial_md5_checksum'] and main['partial_md5_checksum']==alternate['partial_md5_checksum'] and (main['file_path']==alternate['file_path'] or (main['document_state']==alternate['document_state']=='never' and main['metadata_path'] and alternate['metadata_path'] and Path(*Path(main['metadata_path']).parts[-2:])==Path(*Path(alternate['metadata_path']).parts[-2:])))
    result={'highlights':[],'bookmarks':[]}
    phone=PHONE/'Android-Live'
    kindle=KINDLE
    def label(item):
        path=item.get('metadata_path')
        if path and Path(path).is_relative_to(phone): return '手机'
        if path and Path(path).is_relative_to(kindle): return 'Kindle'
        return '来源未确认'
    for slot,item,records in [('primary',main,left),('kindle',alternate,right if both else [])]:
        for row in records:
            kind=row.pop('annotation_kind')
            row['device_origin']=label(item)
            if slot=='kindle': row['id']='kindle:'+row['id']
            if slot=='kindle' and row['device_origin']!='Kindle': row['device_origin']='Kindle 副本（来源未确认）'
            key={'highlight':'highlights','bookmark':'bookmarks'}.get(kind)
            if key: result[key].append(row)
    source_states=[]
    for item in (main, alternate if both else None):
        if item and label(item) in ('手机','Kindle'):
            source_states.append({'source':label(item),'state':item['status'],'progress':item['progress_percentage']})
    result['source_states']=source_states
    result['effective_complete']=any(x['state']=='complete' for x in source_states)
    return result

def send(handler,status,mime,body):
    handler.send_response_only(status)
    handler.send_header('Content-Type',mime)
    handler.send_header('Content-Length',str(len(body)))
    handler.send_header('Cache-Control','no-store')
    handler.end_headers()
    handler.wfile.write(body)
    return True

def handle(handler,target,root):
    if handler.command!='GET': return False
    if target.path.startswith(ENDPOINT):
        identifier=target.path.removeprefix(ENDPOINT)
        if not re.fullmatch(r'[A-Za-z0-9_-]{8,128}',identifier):
            return send(handler,404,'application/json',b'{}')
        try: notes=get_notes(handler.server.data/'library.sqlite',root/KINDLE_DATA/'library.sqlite',root,identifier)
        except (sqlite3.Error,OSError): notes=None
        if notes is None: return send(handler,404,'application/json',b'{}')
        return send(handler,200,'application/json; charset=utf-8',json.dumps(notes,ensure_ascii=False).encode())
    if target.path==DETAIL:
        try:
            with closing(http.client.HTTPConnection('127.0.0.1',handler.server.backend,timeout=5)) as c:
                c.request('GET',DETAIL,headers={'Accept-Encoding':'identity'})
                r=c.getresponse()
                if r.status!=200: return False
                body=r.read().decode('utf8')
            for a,b in SWAPS:
                if body.count(a)!=1: return False
                body=body.replace(a,b,1)
            return send(handler,200,'text/javascript; charset=utf-8',body.encode())
        except (OSError,ValueError,http.client.HTTPException): return False
    return False

def matching_kindle_records(c, root):
    kpath=root/KINDLE_DATA/'library.sqlite'
    if not kpath.is_file(): return set()
    with closing(ro(kpath)) as k:
        tracked={i:(p,h) for i,p,h in k.execute(f"""SELECT id,file_path,partial_md5_checksum FROM library_items
            WHERE document_state='present' AND content_type='book' AND ({RECORD})""") if h}
    return {i for i,p,h in c.execute("SELECT id,file_path,partial_md5_checksum FROM library_items") if h and tracked.get(i)==(p,h)}

def launch_kindle_watch(root, calibre, port=18768, data_dir=KINDLE_DATA, one_shot=False):
    """Keep the read-only Kindle index watching its Syncthing inbox while the main shelf runs."""
    def guarded():
        while True:
            try:
                with socket.socket() as s:
                    s.settimeout(.4)
                    busy=s.connect_ex(('127.0.0.1',port))==0
                if not busy:
                    env={k:v for k,v in os.environ.items() if not k.upper().startswith('KOSHELF_')}
                    with open(root/f'DeviceNotes-Kindle-{port}.log','ab',buffering=0) as log:
                        p=subprocess.Popen([str(root/'app'/'koshelf.exe'),'serve','--bind-address','127.0.0.1',
                           '--port',str(port),'--library-path',str(BOOKS),
                           '--docsettings-path',str(KINDLE),'--hashdocsettings-path',str(OVERLAY),
                           '--data-path',str(root/data_dir),'--include-unread','--archive-enabled','false'],
                           cwd=root,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
                    if one_shot: return
                    p.wait()
            except OSError as e:
                print('Kindle index startup failed:', e,flush=True)
            if one_shot: return
            time.sleep(15)
    t=threading.Thread(target=guarded,daemon=True)
    t.start()
    return t



def kindle_complete_ids(db, root):
    kindle=root/KINDLE_DATA/'library.sqlite'
    if not kindle.is_file(): return set()
    with closing(ro(kindle)) as c:
        finished={i:(p,h) for i,p,h,m in c.execute("SELECT i.id,i.file_path,i.partial_md5_checksum,f.metadata_path FROM library_items i JOIN library_item_fingerprints f ON f.item_id=i.id WHERE i.document_state='present' AND i.content_type='book' AND i.status='complete'") if h and m and Path(m).is_relative_to(KINDLE)}
    with closing(ro(db)) as c:
        return {i for i,p,h in c.execute("SELECT id,file_path,partial_md5_checksum FROM library_items WHERE document_state='present' AND content_type='book'") if h and finished.get(i)==(p,h)}
