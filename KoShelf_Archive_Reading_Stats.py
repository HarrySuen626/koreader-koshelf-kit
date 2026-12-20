"""Import validated private device snapshots from the existing Syncthing folder."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import datetime as dt, json, os, re, sqlite3, tempfile, time
from KoShelf_Archive_Config import MAIN_DATA, STATE, key

MAX=14_000_000
ROW=re.compile(rb'([0-9a-f]{32})\t([0-9]{9,10})\t([0-9]{1,5})')
from KoShelf_Archive_Config import STATS_DEVICES as DEVICES
def ro(p):
    return closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=3))
def safe(path):
    return not path.is_symlink() and not path.is_junction()
def snapshot(path, device, cutoff):
    if not safe(path) or not path.is_file() or not 1<=path.stat().st_size<=MAX:return None
    with path.open("rb") as file:data=file.read(MAX+1)
    if len(data)>MAX or not data.endswith(b"\n"):return None
    lines=data.splitlines()
    if not 2<=len(lines)<=200001 or lines[0]!=b"koreader-reading-times-v1\t"+device.encode():return None
    rows=[]
    for line in lines[1:]:
        m=ROW.fullmatch(line)
        if not m:return None
        h,t,d=m.groups(); t,d=int(t),int(d)
        if not(946684800<=t<=cutoff and 1<=d<=86400):continue
        rows.append((device,h.decode(),t,d))
    return rows

def stamp(s):return dt.datetime.fromtimestamp(s,dt.timezone.utc).isoformat(timespec="seconds")
def merged(rows, cutoff):
    end=total=0; src=set(); first=None; latest=""
    for a,d,device in sorted(rows):
        b=min(a+d,cutoff)
        if first is None:first=a
        total+=max(0,b-max(a,end))
        if b>end:end=b;latest=device
        src.add(device)
    if not total:return None
    return {"first":stamp(first),"last":stamp(end),"seconds":total,
            "sources":"、".join(label for d,label in DEVICES.items() if d in src),
            "lastSource":DEVICES[latest]}

def capture(home,state=STATE):
    relay=home/"Progress-Relay"
    if not relay.is_dir() or not state.is_dir() or not safe(relay) or not safe(state):return {}
    db=state/"reading-stats-events.sqlite"; out=state/"reading-statistics.json"
    if not safe(db) or not safe(out):raise OSError("Unexpected reading statistics link")
    cutoff=int(time.time()+600); received={}
    with closing(sqlite3.connect(db,timeout=8)) as c,c:
        c.execute("""CREATE TABLE IF NOT EXISTS events(
         device TEXT NOT NULL, digest TEXT NOT NULL, start INTEGER NOT NULL, duration INTEGER NOT NULL,
         PRIMARY KEY(device,digest,start)) WITHOUT ROWID""")
        for device in DEVICES:
            rows=snapshot(relay/f"reading-stats-{device}-v1.tsv",device,cutoff)
            if rows:
                c.executemany("""INSERT INTO events VALUES(?,?,?,?)
                ON CONFLICT(device,digest,start) DO UPDATE SET duration=max(excluded.duration,events.duration)
                WHERE excluded.duration>events.duration""",rows)
                received[device]=len(rows)
        with ro(state/"archive.sqlite") as arc:
            objects={key(p):h for p,h in arc.execute("select archive_path,sha256 from objects")}
        by=defaultdict(set)
        with ro(home/MAIN_DATA/"library.sqlite") as cat:
            for p,d in cat.execute("""select file_path,partial_md5_checksum from library_items
              where content_type='book' and document_state='present' and is_archived=0"""):
                if p and key(p) in objects and d:by[d.lower()].add(objects[key(p)])
        intervals=defaultdict(list)
        for d,a,n,src in c.execute("select digest,start,duration,device from events where start<=?",(cutoff,)):
            if src not in DEVICES:continue
            if len(by.get(d,()))==1:intervals[next(iter(by[d]))].append((a,n,src))
        previous={}
        if out.is_file() and out.stat().st_size<=2_000_000:
            previous=json.loads(out.read_text(encoding="utf-8"))
        assert isinstance(previous,dict)
        result=dict(previous)
        for sha,rows in intervals.items():
            row=merged(rows,cutoff)
            if not row:continue
            old=result.get(sha)
            if old:
                row["first"]=min(row["first"],old["first"])
                row["seconds"]=max(row["seconds"],old["seconds"])
                if old["last"]>row["last"]:row["last"],row["lastSource"]=old["last"],old["lastSource"]
                row["sources"]="、".join(x for x in DEVICES.values() if x in row["sources"] or x in old["sources"])
            result[sha]=row
        if result!=previous:
            with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=state,prefix=".reading-stats-",suffix=".tmp",delete=False) as f:
                tmp=Path(f.name)
                json.dump(result,f,ensure_ascii=False,separators=(",",":"));f.flush();os.fsync(f.fileno())
            try:os.replace(tmp,out)
            finally:tmp.unlink(missing_ok=True)
        return {"snapshots":received,"known_books":len(result),"events":c.execute("select count(*) from events").fetchone()[0]}
