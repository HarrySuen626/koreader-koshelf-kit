"""Read-only subject index for the desktop KoShelf catalog."""
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from KoShelf_Archive_Config import provenance,PHONE,KINDLE,KINDLE_DATA,MAIN_DATA,STATE,STATS_DEVICES
import json, os, re, sqlite3, time, unicodedata

THEMES = [
 ('social','社会与纪实',[
  ('reportage','调查纪实',r'纪实|紀實|调查报道|深度报道|\breportage\b|\binvestigative journalism\b'),
  ('people','人物与回忆',r'传记|傳記|回忆录|回憶錄|自传|自傳|\bbiograph(?:y|ies|ical)\b|\bauto?biograph(?:y|ies|ical)\b|\bmemoirs?\b'),
  ('travel','旅行与田野',r'旅行|游记|遊記|田野|人类学|人類學|民族志|\btravel(?:ogues?)?\b|\banthropology\b|\bethnology\b')],
  r'非虚构|非虛構|\bnon[- ]?fiction\b|社科|社会科学|社會科學|社会学|社會學|\bsocial science\b|\bsociology\b'),
 ('history','历史与政治',[],r'历史|歷史|史学|军事|軍事|政治|政经|政經|\bhistory\b|\bhistorical nonfiction\b|\bpolitic(?:s|al)\b|\bmilitary\b'),
 ('fiction','小说',[
  ('sf','科幻与奇幻',r'科幻|奇幻|魔幻|\bscience fiction\b|\bfantasy\b|^sf$'),
  ('mystery','推理与悬疑',r'推理|悬疑|懸疑|侦探|偵探|\bmystery\b|\bdetective\b|\bthrillers?\b')],
  r'小说|小說|\bfiction\b|(?:^|:\s*)novels?$'),
 ('arts','文学与艺术',[],r'文学|文學|散文|诗词|詩詞|诗歌|詩歌|戏剧|戲劇|艺术|藝術|书法|書法|随笔|隨筆|\bliterary essays\b|\bliterary criticism\b|\bpoetry\b|\bplays\b|\bfine arts\b|\bcalligraphy\b|\bphotography\b'),
 ('ideas','哲学与认知',[],r'哲学|哲學|认识|認識|认知|認知|心理学|心理學|\bphilosophy\b|\bcognition\b|\bpsychology\b|\bepistemology\b'),
 ('business','经济与商业',[],r'政经|政經|经济|經濟|金融|商业|商業|管理|投资|投資|\beconomics\b|\bfinance\b|\bbusiness\b|\binvesting\b|\bentrepreneurship\b'),
 ('science','科学与技术',[],r'生物学|生物學|物理学|物理學|化学|化學|统计学|統計學|数学|數學|科普|计算机|計算機|编程|編程|人工智能|专业书籍|\b(?:computer science|biology|mathematics|statistics|physics|chemistry|programming|popular science|technology|artificial intelligence)\b'),
 ('reference','语言与工具书',[],r'辞典|辭典|词典|詞典|字典|工具书|工具書|语言学习|語言學習|\bdictionar(?:y|ies)\b|\breference\b|\blanguage learning\b|\bthesaurus\b'),
]
DISPLAY=[{'id':k,'label':label,'children':[{'id':sub,'label':slabel} for sub,slabel,_ in children]} for k,label,children,_ in THEMES]
RULES=[(k,re.compile(rule,re.I),[(sub,re.compile(reg,re.I)) for sub,_,reg in children]) for k,_,children,rule in THEMES]
# Titles are supplemental only. Keep this list precise and leave ambiguous books unclassified.
TITLE_RULES=[
 ('social','reportage',r'在伊拉克脚下揾钱|在伊拉克腳下搵錢|在伊拉克[腳脚]下[揾搵]錢|扫地出门|掃地出門|江城|寻路中国|魚翅與花椒|鱼翅与花椒'),
 ('social','travel',r'游记|遊記|旅行记|旅行記|骑行记|騎行記|普罗旺斯的一年|普羅旺斯的一年|^冬牧场$|^冬牧場$'),
 ('social','people',r'回憶錄|回忆录|自传|自傳|(?:传记|傳記)'),
 ('fiction','sf',r'^三体(?:[：:（( ⅠⅡⅢ一二三123].*)?$|^银河帝国|^銀河帝國|^沙丘(?:[：:（( ⅠⅡⅢ一二三123].*)?$'),
 ('history',None,r'通史|世界史|中国史|中國史|简明历史|簡明歷史|近代史|现代史|現代史|全球史|战争史|戰爭史'),
 ('science',None,r'统计学|統計學|量子力学|量子力學|分子生物学|分子生物學|机器学习|機器學習|深度学习|深度學習|^Python\b|^Introduction to Algorithms\b'),
 ('ideas',None,r'哲学史|哲學史|^论语(?:[：:（( ].*)?$|^論語(?:[：:（( ].*)?$|^沉思录(?:[：:（( ].*)?$|^沉思錄(?:[：:（( ].*)?$'),
 ('reference',None,r'词典|詞典|字典|\b(?:dictionary|thesaurus)\b'),
]
TITLE_RULES=[(k,s,re.compile(p,re.I)) for k,s,p in TITLE_RULES]

def norm(s):
    return unicodedata.normalize('NFKC',str(s)).strip()
TITLE_HINTS = []
hint_file=Path(__file__).with_name('KoShelf-Theme-Title-Hints.txt')
if hint_file.is_file():
    for line in hint_file.read_text(encoding='utf-8').splitlines():
        group,*titles=line.split('|')
        top,_,sub=group.partition('/')
        TITLE_HINTS.append((top,sub,tuple(norm(t).casefold() for t in titles if t.strip())))
def title_hint(text):
    text=norm(text).strip(' 《【"').casefold()
    text=re.sub(r'^\d{4,}_','',text)
    return text
def unpack(s, typ):
    try:
        value=json.loads(s or 'null')
        return value if isinstance(value,typ) else typ()
    except (ValueError,TypeError): return typ()
def ro(path):
    return closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2))
def key(path):
    return os.path.normcase(os.path.normpath(str(path)))
def classify(tags,title):
    result=set()
    tags=[norm(t) for t in tags]
    for k,r,subs in RULES:
        for tag in tags:
            # A metadata label such as "Historical Fiction" is fiction, not evidence of nonfiction history.
            clean=re.sub(r'\bnon[- ]?fiction\b','',tag,flags=re.I) if k=='fiction' else tag
            if r.search(clean): result.add(k)
            for sub,sr in subs:
                if sr.search(clean): result.update((k,sub))
    for k,sub,r in TITLE_RULES:
        if r.search(norm(title)):
            result.add(k)
            if sub: result.add(sub)
    hint=title_hint(title)
    for top,sub,starts in TITLE_HINTS:
        if hint.startswith(starts):
            result.add(top)
            if sub: result.add(sub)
    return sorted(result)
# The index merges only the same KoShelf item and file fingerprint.
import datetime, math

SQL_ROWS="""SELECT i.id,i.file_path,i.title,i.subjects_json,i.series_json,i.format,
 i.created_at,i.status,i.progress_percentage,i.partial_md5_checksum,f.metadata_path,i.document_state,
 (SELECT count(*) FROM library_annotations a WHERE a.item_id=i.id AND a.annotation_kind='highlight'),i.last_open_at,
 (SELECT max(a.datetime) FROM library_annotations a WHERE a.item_id=i.id AND a.annotation_kind='highlight')
 FROM library_items i LEFT JOIN library_item_fingerprints f ON f.item_id=i.id
 WHERE i.content_type='book'"""
STATUS_DATE=re.compile(r'^\d{4}-\d\d-\d\d$')
SUMMARY=re.compile(r'(?ms)^    \["summary"\]\s*=\s*\{(.*?)^    \}')
def dateonly(path,source):
    if not path: return None
    try:
        p=Path(path).resolve(strict=True)
        if not p.is_relative_to(source.resolve()) or p.suffix.lower()!='.lua' or p.stat().st_size>3_000_000:return None
        m=SUMMARY.search(p.read_text(encoding='utf-8',errors='replace'))
        if not m or not re.search(r'\["status"\]\s*=\s*"complete"',m[1]):return None
        stamp=re.search(r'\["modified"\]\s*=\s*"([^"]+)"',m[1])
        return datetime.date.fromisoformat(stamp[1]).isoformat() if stamp and STATUS_DATE.fullmatch(stamp[1]) else None
    except (OSError,ValueError):return None

def isotime(s):
    try:
        t=datetime.datetime.fromisoformat(s)
        return t.astimezone(datetime.timezone.utc).isoformat() if t.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None


HASH_ID=re.compile(r'[a-f0-9]{32}')
def progress_records(root):
    """Only use the embedded time of an actual reading-progress entry."""
    relay=(root/'Progress-Relay').resolve()
    output={}
    now=time.time()
    for file in relay.glob('*/*/syncery-progress.json'):
        try:
            digest=file.parent.name
            if not HASH_ID.fullmatch(digest) or file.parent.parent.name!=digest[:2]:continue
            if not file.resolve(strict=True).is_relative_to(relay) or file.stat().st_size>1_000_000:continue
            payload=json.loads(file.read_text(encoding='utf-8-sig'))
            entries=payload.get('entries') if isinstance(payload,dict) else None
            if not isinstance(entries,dict):continue
            candidates=[]
            for device,entry in entries.items():
                if not isinstance(entry,dict) or entry.get('device_id')!=device:continue
                ts=entry.get('timestamp')
                if type(ts) not in (int,float) or not 946684800<=ts<=now+600:continue
                page=entry.get('page')
                if type(page) not in (int,float) or not 1<=page<=10000000:continue
                path=entry.get('file')
                kind=('手机' if path.startswith('/storage/emulated/') else 'Kindle' if path.startswith('/mnt/us/') else '设备') if isinstance(path,str) else '设备'
                candidates.append((datetime.datetime.fromtimestamp(ts,datetime.timezone.utc).isoformat(timespec='seconds'),kind+'进度记录'))
            if candidates:output[digest]=candidates
        except (OSError,UnicodeError,ValueError,TypeError):continue
    return output

def recent_progress(root):
    return {digest:max(rows) for digest,rows in progress_records(root).items()}

def recent_time(stamp):
    # Use only real timestamps and a single normalized format for lexical sorting.
    iso=isotime(stamp)
    if iso:
        t=datetime.datetime.fromisoformat(iso)
        if 946684800<=t.timestamp()<=time.time()+600:return t.isoformat(timespec='seconds')
    return None

def choose_recent(sessions, annotations):
    candidates=[(t,1,src) for t,src in sessions if t]+[(t,0,src) for t,src in annotations if t]
    if not candidates:return None,None,False
    t,exact,source=max(candidates)
    return t,source,not bool(exact)

def optional_starts(root):
    # Copy only consistent KOReader statistics snapshots into this optional, local folder.
    result={}
    for path in sorted((root/'Theme-Statistics').glob('*.sqlite')):
        try:
            with ro(path) as c:
                for digest,t in c.execute("""SELECT b.md5,min(p.start_time) FROM book b JOIN page_stat_data p ON p.id_book=b.id
                       WHERE b.md5 IS NOT NULL AND p.start_time BETWEEN 946684800 AND ? AND p.duration>0 GROUP BY b.md5""",(int(time.time()+86400),)):
                    if re.fullmatch(r'[a-fA-F0-9]{32}',digest or ''):
                        d=digest.lower()
                        result[d]=min(result.get(d,t),t)
        except (OSError,sqlite3.Error):continue
    return result

def reading_statistics(state=STATE):
    """Verified device aggregates keyed by independent archive edition."""
    file = state/'reading-statistics.json'
    try:
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 2_000_000:
            return {}
        data = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data,dict):return {}
    out={}
    for sha,row in data.items():
        if not re.fullmatch(r'[a-f0-9]{64}',sha) or not isinstance(row,dict):continue
        begin,end=recent_time(row.get('first')),recent_time(row.get('last'))
        seconds=row.get('seconds')
        if not begin or not end or begin>end or type(seconds) is not int or seconds<=0:continue
        src=row.get('sources')
        last_src=row.get('lastSource')
        if not isinstance(src,str) or not all(part in STATS_DEVICES.values() for part in src.split('、')) or last_src not in STATS_DEVICES.values():continue
        out[sha]={'first':begin,'last':end,'seconds':seconds,'sources':src,'lastSource':last_src}
    return out

def opening_history(state=STATE):
    file=state/'opening-history.json'
    try:
        if file.is_symlink() or not file.is_file() or file.stat().st_size>2_000_000:return {}
        data=json.loads(file.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
    if not isinstance(data,dict):return {}
    out={}
    for sha,v in data.items():
        if not re.fullmatch(r'[0-9a-f]{64}',sha) or not isinstance(v,dict):continue
        t=recent_time(v.get('last'))
        source=v.get('source')
        if t and source in ('KOReader 打开记录：手机','KOReader 打开记录：Kindle'):out[sha]=(t,source)
    return out

def first_recorded(root, state=STATE, capture=False):
    """Keep first trustworthy event per archived content, independently of UI sessions."""
    archive = state/'archive.sqlite'
    history = state/'first-reading.sqlite'
    with ro(archive) as c:
        by_path = {key(p): sha for p,sha in c.execute("SELECT archive_path,sha256 FROM objects")}
    if capture:
        known_sha=set(by_path.values())
        candidates = defaultdict(set)
        with ro(root/MAIN_DATA/'library.sqlite') as c:
            for id,path,digest in c.execute("""SELECT id,file_path,partial_md5_checksum FROM library_items
                 WHERE content_type='book' AND document_state='present' AND is_archived=0"""):
                sha=by_path.get(key(path))
                d=(digest or '').lower()
                if sha and HASH_ID.fullmatch(d):
                    candidates[d].add(sha)
        evidence = defaultdict(list)
        for d,rows in progress_records(root).items():
            if len(candidates.get(d,()))==1:
                evidence[next(iter(candidates[d]))].extend(rows)
        for d,stamp in optional_starts(root).items():
            if len(candidates.get(d,()))==1 and stamp <= time.time()+600:
                iso=datetime.datetime.fromtimestamp(stamp,datetime.timezone.utc).isoformat(timespec='seconds')
                evidence[next(iter(candidates[d]))].append((iso,'KOReader 阅读统计'))
        for sha, row in reading_statistics(state).items():
            if sha in known_sha:
                evidence[sha].append((row['first'],'KOReader 阅读统计：'+row['sources']))
        if evidence:
            if history.is_symlink() or history.is_junction(): raise OSError('Unexpected reading-history link')
            with closing(sqlite3.connect(history,timeout=5)) as c,c:
                c.execute('''CREATE TABLE IF NOT EXISTS first_read(
                    sha256 TEXT PRIMARY KEY, read_at TEXT NOT NULL, source TEXT NOT NULL)''')
                c.executemany('''INSERT INTO first_read VALUES(?,?,?)
                    ON CONFLICT(sha256) DO UPDATE SET read_at=excluded.read_at, source=excluded.source
                    WHERE excluded.read_at < first_read.read_at''',
                    [(sha,*min(rows)) for sha,rows in evidence.items()])
    if not history.is_file():
        return by_path,{}
    if history.is_symlink() or history.is_junction(): raise OSError('Unexpected reading-history link')
    with ro(history) as c:
        saved={sha:(dt,source) for sha,dt,source in c.execute("SELECT sha256,read_at,source FROM first_read")}
    return by_path,saved

def disk_stamp(p):
    try:return p.stat().st_mtime_ns
    except OSError:return 0

def get_overrides(root):
    p=root/'KoShelf-Theme-Corrections.json'
    if not p.is_file():return {}
    obj=json.loads(p.read_text(encoding='utf-8-sig'))
    valid={x['id'] for x in DISPLAY}|{s['id'] for x in DISPLAY for s in x['children']}
    return {k:{field:v[field] for field in ('topics','title','authors') if field in v} for k,v in obj.items()
            if re.fullmatch(r'[a-f0-9]{32}',k) and isinstance(v,dict) and v.get('topics')
            and set(v['topics'])<=valid}

@lru_cache(maxsize=5)
def build(data,calibre,bucket,override_stamp):
    root=data.parent
    tags,series=defaultdict(list),{}
    with ro(calibre/'metadata.db') as c:
        added={key(calibre/path):isotime(ts) for path,ts in c.execute('SELECT path,timestamp FROM books')}
        for rel,t in c.execute('SELECT b.path,t.name FROM books b JOIN books_tags_link l ON l.book=b.id JOIN tags t ON t.id=l.tag'):
            tags[key(calibre/rel)].append(t)
        for rel,s,num in c.execute('SELECT b.path,s.name,b.series_index FROM books b JOIN books_series_link l ON l.book=b.id JOIN series s ON s.id=l.series'):
            series[key(calibre/rel)]=(s,num)
    origins=provenance()
    fixes=get_overrides(root)
    try:
        first_paths, first_dates = first_recorded(root)
    except (OSError,sqlite3.Error):
        first_paths, first_dates = {},{}
    progress_times=recent_progress(root)
    stats=reading_statistics()
    opened_history=opening_history()
    right={}
    try:
        with ro(root/KINDLE_DATA/'library.sqlite') as c:right={row[0]:row for row in c.execute(SQL_ROWS)}
    except (OSError,sqlite3.Error):pass
    phone=PHONE/'Android-Live'
    kindle=KINDLE
    out={}
    with ro(data/'library.sqlite') as c:
        for row in c.execute(SQL_ROWS):
            id,file,title,raw_subjects,raw_series,fmt,created,state,pct,digest,meta,availability,notes,last_open,last_highlight=row
            rel=origins.get(key(file),{}).get('calibre')
            folder=key(calibre/rel) if rel else key(Path(file).parent)
            labels=unpack(raw_subjects,list)+tags.get(folder,[])
            s=unpack(raw_series,dict)
            name,num=series.get(folder,(None,None))
            peer=right.get(id)
            if not(peer and digest and peer[9]==digest and (peer[1]==file or
                    (availability==peer[11]=='never' and meta and peer[10] and Path(meta).parts[-2:]==Path(peer[10]).parts[-2:]))):peer=None
            tracks=[row]+([peer] if peer and peer[10] and Path(peer[10]).is_relative_to(kindle) else [])
            fractions=[a[8] for a in tracks if isinstance(a[8],(int,float)) and math.isfinite(a[8]) and 0<=a[8]<=1]
            finished=[dateonly(a[10],phone if n==0 else kindle) for n,a in enumerate(tracks) if a[7]=='complete']
            finished=[d for d in finished if d]
            imported=added.get(folder)
            sha=first_paths.get(key(file))
            opened, opened_source = first_dates.get(sha,(None,None))
            stat=stats.get(sha) if state!='missing' else None
            sessions=[(recent_time(a[13]),'打开书籍记录') for a in tracks]
            relay=progress_times.get((digest or '').lower())
            if relay:sessions.append(relay)
            if stat:sessions.append((stat['last'],'KOReader 阅读统计：'+stat['lastSource']))
            if sha in opened_history and state!='missing':sessions.append(opened_history[sha])
            annotations=[(recent_time(a[14]),'书籍最近一条已同步高亮的创建时间') for a in tracks]
            recent,reason,from_note=choose_recent(sessions,annotations)
            out[id]={'recentRead':recent,'recentSource':reason,'recentFromNote':from_note,'topics':classify(labels+[str(s.get('name') or name or '')],title),'series':str(s.get('name') or name or '')[:220],
                     'index':str(s.get('index') or num or '')[:24], 'format':str(fmt or '')[:16],
                     'progress':max(fractions) if fractions else None,
                     'added':imported or isotime(created),'addedSource':'Calibre 入库记录' if imported else 'KoShelf 首次收录',
                     'started':opened,'startedSource':opened_source,
                     'readingSeconds':stat['seconds'] if stat else None,
                     'readingSources':stat['sources'] if stat else None,
                     'finished':min(finished) if finished else None,
                     'mobileNotes':notes,'kindleNotes':tracks[1][12] if len(tracks)==2 else 0,
                     **fixes.get(id,{})}
    return {'themes':DISPLAY,'books':out}

def index(data,calibre,desktop_db=None,digest_for=None):
    result=build(data,calibre,int(time.monotonic()//30),disk_stamp(data.parent/'KoShelf-Theme-Corrections.json'))
    counts=defaultdict(int)
    desktop_latest={}
    if desktop_db and desktop_db.is_file() and digest_for:
        with ro(desktop_db) as c:
            grouped=c.execute("SELECT book_id,digest,count(*),max(created_at) FROM notes GROUP BY book_id,digest").fetchall()
        checked={}
        for id,digest,num,made in grouped:
            if id not in result['books']:continue
            if id not in checked:
                try:checked[id]=digest_for(id)
                except (OSError,sqlite3.Error):checked[id]=None
            if checked[id]==digest:
                counts[id]+=num
                t=recent_time(made)
                if t and t>desktop_latest.get(id,''):desktop_latest[id]=t
    out={}
    for k,v in result['books'].items():
        t=desktop_latest.get(k)
        latest={'recentRead':t,'recentSource':'电脑网页最近一条高亮或批注的创建时间','recentFromNote':True} if t and t>(v.get('recentRead') or '') else {}
        out[k]={**v,**latest,'desktopNotes':counts[k]}
    return {'themes':result['themes'],'books':out}
