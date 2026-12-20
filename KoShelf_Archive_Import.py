"""Verified, append-only KoShelf originals. Never copies deletion back to either source."""
import argparse, datetime, hashlib, json, msvcrt, os, re, shutil, sqlite3, stat, sys, tempfile, time, uuid, zipfile
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree as ET

HOME=Path(__file__).resolve().parent
from KoShelf_Archive_Config import ARCHIVE as ROOT, BOOKS_SOURCE as BOOKS, CALIBRE_SOURCE as CALIBRE, EXPECTED_HOST, NOTE_INBOXES
LIVE=HOME/'combined-enriched-data'/'library.sqlite'
FORMATS={'.epub','.azw3','.mobi','.pdf','.azw','.docx','.prc','.kepub','.txt','.fb2','.djvu','.djv','.cbz','.cbr','.html','.htm','.lit','.pdb','.rtf','.tpz','.kfx','.lrf','.chm','.zip','.odt','.zfb2'}
LAYOUT='KoShelf verified archive v1'
THEME={'sf':'科幻','fiction':'小说','travel':'游记','people':'传记','social':'纪实','history':'历史','arts':'散文','ideas':'哲学','business':'商业金融','science':'科普','reference':'工具书'}
SCHEMA="""CREATE TABLE IF NOT EXISTS objects(sha256 TEXT PRIMARY KEY, archive_path TEXT NOT NULL UNIQUE COLLATE NOCASE, size INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources(source_path TEXT PRIMARY KEY COLLATE NOCASE, source_kind TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES objects(sha256), old_item_id TEXT, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, calibre_rel TEXT, archived_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS sources_old_id ON sources(old_item_id);
CREATE INDEX IF NOT EXISTS sources_sha ON sources(sha256);"""

def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')

def ro(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=8)

def info(p):
    return p.stat(follow_symlinks=False)

def file_ready(s):
    return stat.S_ISREG(s.st_mode) and not (getattr(s,'st_file_attributes',0)&0x00441000)

def is_reparse(p):
    return bool(getattr(info(p),'st_file_attributes',0)&0x400)

def details(p):
    s=info(p)
    if not file_ready(s) or not s.st_size:
        raise ValueError('Empty, unsupported or offline source')
    return s.st_size,s.st_mtime_ns

def protect_dir(p,root):
    p.mkdir(parents=True,exist_ok=True)
    for q in (p,*p.parents):
        if not q.is_relative_to(root):
            break
        if not q.is_dir() or is_reparse(q):
            raise RuntimeError('Archive requires ordinary physical folders')
    if not p.resolve(strict=True).is_relative_to(root):
        raise RuntimeError('Unexpected archive folder')
    return p

def make_root(root,books,calibre):
    root=root.absolute()
    if root.resolve() != root or any(p.exists() and is_reparse(p) for p in (root,*root.parents)):
        raise RuntimeError('Archive root is not an ordinary disk path')
    for source in (books,calibre):
        if root.is_relative_to(source.resolve()) or source.resolve().is_relative_to(root):
            raise RuntimeError('Archive and source overlap')
    root.mkdir(parents=True,exist_ok=True)
    marker=root/'.archive-state'/'archive-format.txt'
    if marker.is_file() and not is_reparse(marker):
        if marker.read_text(encoding='utf-8').strip()!=LAYOUT:
            raise RuntimeError('Unknown archive format')
    else:
        if any(root.iterdir()):
            raise RuntimeError('Destination contains unrelated data; nothing was imported')
        protect_dir(marker.parent,root)
        with marker.open('x',encoding='utf-8') as f:
            f.write(LAYOUT+'\n')
    return root,protect_dir(root/'Books',root),protect_dir(root/'.archive-state',root)

def same_digest(p,checksum,length):
    try:
        if details(p)[0]!=length or is_reparse(p):
            return False
        with p.open('rb') as f:
            return hashlib.file_digest(f,'sha256').hexdigest()==checksum
    except (OSError,ValueError):
        return False

def stream_copy(path,stage):
    initial=details(path)
    target=stage/(uuid.uuid4().hex+'.part')
    h=hashlib.sha256()
    try:
        with path.open('rb') as src,target.open('xb') as dst:
            st=os.fstat(src.fileno())
            if (st.st_size,st.st_mtime_ns)!=initial:
                raise OSError('Source changed before reading')
            while data:=src.read(1024*1024):
                h.update(data); dst.write(data)
            end=os.fstat(src.fileno())
            if (end.st_size,end.st_mtime_ns)!=initial or details(path)!=initial:
                raise OSError('Source changed during copy')
            dst.flush();os.fsync(dst.fileno())
        digest=h.hexdigest()
        if not same_digest(target,digest,initial[0]):
            raise OSError('Copied data did not pass SHA-256 verification')
        return target,digest,initial
    except BaseException:
        target.unlink(missing_ok=True)
        raise

def classify(p):
    title=p.stem
    tags=[]
    if p.suffix.lower() in ('.epub','.kepub'):
        try:
            with zipfile.ZipFile(p) as z:
                for item in z.infolist():
                    if not item.filename.lower().endswith('.opf') or item.file_size>512000:
                        continue
                    x=ET.fromstring(z.read(item))
                    for n in x.iter():
                        k=n.tag.rsplit('}',1)[-1]
                        if n.text and k=='subject':
                            tags.append(n.text[:512])
                        if n.text and k=='title':
                            title=n.text[:512]
                    break
        except (OSError,ValueError,LookupError,ET.ParseError,zipfile.BadZipFile,NotImplementedError):
            pass
    try:
        from KoShelf_Theme_Catalog import classify as classify_book
        themes=classify_book(tags,title)
        return next((THEME[t] for t in ('sf','people','travel','fiction','business','history','science','ideas','arts','social','reference') if t in themes),'待分类')
    except (OSError,ImportError,ValueError):
        return '待分类'

def files(root):
    def fail(e):
        raise e
    for folder,dirs,names in os.walk(root,onerror=fail):
        d=Path(folder)
        dirs[:]=[x for x in dirs if not (x.startswith('.') or x.casefold().endswith('.sdr') or (d/x).is_symlink() or (d/x).is_junction())]
        for n in names:
            p=d/n
            if not n.startswith(('.','~','~$')) and p.suffix.lower() in FORMATS and not p.is_symlink():
                yield p

def old_ids(db):
    if not db.is_file():return {}
    with closing(ro(db)) as c:
       return {os.path.normcase(path):id for id,path in c.execute('SELECT id,file_path FROM library_items WHERE content_type="book"')}

def checked_object(archive_path,contents):
    p=Path(archive_path)
    allowed=(contents,contents.parent/'Variants')
    if not p.is_absolute() or not any(p.is_relative_to(base) and p.resolve().is_relative_to(base) for base in allowed):
        raise RuntimeError('Invalid object path in archive manifest')
    return p

def checked_suffix(name,digest):
    p=Path(name)
    return p.stem[:155]+' ['+digest+']'+p.suffix

def source_import(db,path,source,source_kind,content_root,archive_root,stage,ids,bootstrap):
    relative=path.relative_to(source)
    if not path.resolve(strict=True).is_relative_to(source.resolve(strict=True)):
        raise RuntimeError('Unexpected source path')
    sz,mtime=details(path)
    history=db.execute("""SELECT s.size,s.mtime_ns,s.sha256,o.archive_path,s.old_item_id
           FROM sources s JOIN objects o USING(sha256) WHERE s.source_path=?""",(str(path),)).fetchone()
    old_id=ids.get(os.path.normcase(str(path)))
    if history and (sz,mtime)==(history[0],history[1]):
        existing=checked_object(history[3],content_root)
        if existing.is_file() and existing.stat().st_size==sz and not is_reparse(existing):
            if old_id and old_id!=history[4]:
                db.execute('UPDATE sources SET old_item_id=? WHERE source_path=?',(old_id,str(path)))
                db.commit()
            return 'unchanged'
    if not bootstrap and time.time_ns()-mtime<45_000_000_000:
        return 'pending'
    target,digest,(sz,mtime)=stream_copy(path,stage)
    try:
        canonical=db.execute('SELECT archive_path,size FROM objects WHERE sha256=?',(digest,)).fetchone()
        if canonical:
            dst=checked_object(canonical[0],content_root)
            if not dst.is_file() or is_reparse(dst) or dst.stat().st_size!=sz:
                protect_dir(dst.parent,archive_root)
                if dst.exists():
                    raise OSError('Existing archive object does not match manifest; not overwritten')
                target.rename(dst)
                result='added'
            else:
                result='reused'
        else:
            if source_kind=='calibre':
                rel=Path('Calibre')/relative
            elif len(relative.parts)<=1:
                rel=Path(classify(path))/relative
            else:
                rel=relative
            dst=content_root/rel
            protect_dir(dst.parent,archive_root)
            if dst.exists():
                if same_digest(dst,digest,sz):
                    result='reused'
                else:
                    dst=dst.parent/('不同版本-'+digest[:16])/dst.name
                    protect_dir(dst.parent,archive_root)
                    if dst.exists():
                        if not same_digest(dst,digest,sz):raise OSError('Destination name collision')
                        result='reused'
                    else:
                        result='added'
            else:
                result='added'
            if result=='added':
                # Path.rename on Windows refuses to replace an existing target.
                target.rename(dst)
            db.execute('INSERT INTO objects VALUES(?,?,?,?)',(digest,str(dst),sz,now()))
        db.execute("""INSERT INTO sources VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(source_path) DO UPDATE SET source_kind=excluded.source_kind,sha256=excluded.sha256,
            old_item_id=coalesce(excluded.old_item_id,sources.old_item_id),size=excluded.size,mtime_ns=excluded.mtime_ns,
            calibre_rel=excluded.calibre_rel,archived_at=excluded.archived_at""",
            (str(path),source_kind,digest,old_id,sz,mtime,str(relative.parent) if source_kind=='calibre' else None,now()))
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise
    finally:
        target.unlink(missing_ok=True)

def snapshot_calibre(calibre,state,archive_root,manifest):
    target=protect_dir(state/'Calibre',archive_root)/'metadata.db'
    if not target.exists():
        temporary=target.with_name(uuid.uuid4().hex+'.part')
        try:
            with closing(ro(calibre/'metadata.db')) as src,closing(sqlite3.connect(temporary)) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise OSError('Calibre catalog snapshot verification failed')
            temporary.rename(target)
        finally:
            temporary.unlink(missing_ok=True)
    seen=set()
    for rel, in manifest.execute("SELECT DISTINCT calibre_rel FROM sources WHERE source_kind='calibre' AND calibre_rel IS NOT NULL"):
        rel=Path(rel)
        if rel in seen or rel.is_absolute() or '..' in rel.parts:
            continue
        seen.add(rel)
        for name in ('metadata.opf','cover.jpg'):
            p=calibre/rel/name
            if not p.is_file() or not p.resolve(strict=True).is_relative_to(calibre.resolve(strict=True)):
                continue
            dest=protect_dir(state/'Calibre'/'Companions'/rel,archive_root)/name
            if not dest.exists():
                temp,checksum,size=stream_copy(p,state/'staging')
                try:
                    temp.rename(dest)
                finally:
                    temp.unlink(missing_ok=True)

def mirror_notes(state,archive_root,stage,sources):
    counts={'notes_added':0,'notes_updated':0,'note_errors':0}
    for device,source in sources:
        if not source.is_dir():continue
        mirror=protect_dir(state/'Device-Notes'/device,archive_root)
        history=protect_dir(state/'Device-Notes-History'/device,archive_root)
        for folder,dirs,names in os.walk(source):
            d=Path(folder)
            dirs[:]=[x for x in dirs if not (x.startswith('.') or (d/x).is_symlink() or (d/x).is_junction())]
            for n in names:
                if not (n.casefold().startswith('metadata.') and n.casefold().endswith('.lua')):
                    continue
                src=d/n; rel=src.relative_to(source)
                if src.is_symlink() or not src.resolve(strict=True).is_relative_to(source.resolve()):continue
                dst=mirror/rel
                temp=None
                try:
                    st=details(src)
                    if st[0]>20000000:raise ValueError('Oversize reading metadata')
                    if dst.is_file():
                        ds=details(dst)
                        if is_reparse(dst):raise ValueError('Unexpected archived metadata link')
                        if st==ds:continue
                    temp,checksum,(size,mtime)=stream_copy(src,stage)
                    protect_dir(dst.parent,archive_root)
                    os.utime(temp,ns=(mtime,mtime))
                    if dst.exists():
                        with dst.open('rb') as old:
                            old_sha=hashlib.file_digest(old,'sha256').hexdigest()
                        if old_sha==checksum:
                            os.utime(dst,ns=(mtime,mtime))
                            continue
                        # Keep older bytes before atomically publishing the latest version.
                        sub=hashlib.sha256(str(rel).encode('utf-8')).hexdigest()
                        prior=protect_dir(history/sub,archive_root)/(old_sha+'.lua')
                        if not prior.exists():
                            archived,digest,_=stream_copy(dst,stage)
                            try:
                                if digest!=old_sha:raise OSError('Archived metadata changed')
                                archived.rename(prior)
                            finally:
                                archived.unlink(missing_ok=True)
                        temp.replace(dst)
                        counts['notes_updated']+=1
                    else:
                        temp.rename(dst)
                        counts['notes_added']+=1
                except (ValueError,OSError,RuntimeError):
                    counts['note_errors']+=1
                finally:
                    if temp:temp.unlink(missing_ok=True)
    return counts

def write_status(path,status):
    stage=path.with_name(uuid.uuid4().hex+'.part')
    try:
        with stage.open('x',encoding='utf-8') as f:
            json.dump(status,f,ensure_ascii=False); f.write('\n'); f.flush();os.fsync(f.fileno())
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)

def run(root,books,calibre,live,bootstrap=False,mirror_sources=()):
    if not books.is_dir():
        raise RuntimeError('Books root is unavailable')
    if bootstrap and not (calibre/'metadata.db').is_file():
        raise RuntimeError('Calibre catalog is unavailable')
    root,contents,state=make_root(root,books,calibre)
    for name in ('scan.lock','archive.sqlite','status.json'):
        p=state/name
        if p.exists() and is_reparse(p):
            raise RuntimeError('Unexpected reparse point in archive state')
    status=dict(status='ok',last_run=now(),added=0,reused=0,pending=0,errors=0,total=0,bytes=0)
    with (state/'scan.lock').open('a+b') as lock:
        lock.seek(0,2)
        if not lock.tell():
            lock.write(b'0');lock.flush()
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return {**status,'status':'busy'}
        stage=protect_dir(state/'staging',root)
        with closing(sqlite3.connect(state/'archive.sqlite',timeout=8)) as db:
            db.execute('PRAGMA foreign_keys=ON')
            db.executescript(SCHEMA)
            ids=old_ids(live)
            failures=[]
            for sroot,kind in [(books,'books')]+([(calibre,'calibre')] if bootstrap else []):
                for path in sorted(files(sroot),key=lambda p:(p.parent==sroot,str(p).casefold())):
                    try:
                        outcome=source_import(db,path,sroot,kind,contents,root,stage,ids,bootstrap)
                        if outcome in status:status[outcome]+=1
                    except (ValueError,OSError,RuntimeError,sqlite3.Error) as e:
                        status['errors']+=1
                        if len(failures)<10:
                            failures.append({'file':str(path.relative_to(sroot)),'reason':str(e)})
            if bootstrap:
                try:snapshot_calibre(calibre,state,root,db)
                except (ValueError,OSError,RuntimeError,sqlite3.Error) as e:
                    status['errors']+=1;failures.append({'source':'Calibre metadata','reason':str(e)})
            status.update(mirror_notes(state,root,stage,mirror_sources))
            status['errors']+=status['note_errors']
            status['total'],status['bytes']=db.execute('SELECT count(*),coalesce(sum(size),0) FROM objects').fetchone()
            status['last_run']=now()
            if status['errors']:
                status['status']='warning'
                status['sample_errors']=failures
            write_status(state/'status.json',status)
        return status

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--bootstrap',action='store_true')
    args=ap.parse_args()
    try:
        if EXPECTED_HOST and os.environ.get('COMPUTERNAME','').upper()!=EXPECTED_HOST:
            raise RuntimeError('Wrong computer')
        status=run(ROOT,BOOKS,CALIBRE,LIVE,args.bootstrap,tuple(NOTE_INBOXES.items()))
        if status['status'] != 'busy' and not args.bootstrap and (HOME/'archive-main-data'/'library.sqlite').is_file():
            try:
                from KoShelf_Archive_Theme import first_recorded
                try:
                    from KoShelf_Archive_Reading_Stats import capture as capture_reading_stats
                    capture_reading_stats(HOME)
                except (ValueError,OSError,sqlite3.Error) as stat_error:
                    import sys
                    print('Reading statistics refresh skipped: '+type(stat_error).__name__,file=sys.stderr)
                first_recorded(HOME,capture=True)
            except (ValueError,OSError,sqlite3.Error) as exc:
                import sys
                print('First reading capture skipped: '+type(exc).__name__,file=sys.stderr)
        print(json.dumps(status,ensure_ascii=True))
        return int(status['status']=='warning')
    except (ValueError,OSError,RuntimeError,sqlite3.Error) as e:
        print(json.dumps({'status':'error','last_run':now(),'message':str(e)},ensure_ascii=True))
        return 1

if __name__=='__main__':
    raise SystemExit(main())
