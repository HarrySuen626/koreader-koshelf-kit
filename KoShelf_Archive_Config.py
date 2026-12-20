from pathlib import Path
from contextlib import closing
import json, os, re, sqlite3
HOME=Path(__file__).resolve().parent
CONFIG_PATH=Path(os.environ.get("KOSHELF_KIT_CONFIG",str(HOME/"local-config.json"))).resolve()
def _absolute(value):
    if not isinstance(value,str) or not Path(value).is_absolute():
        raise ValueError("Use absolute paths in local-config.json")
    return Path(value)
with CONFIG_PATH.open(encoding="utf-8-sig") as f:
    CONFIG=json.load(f)
ARCHIVE=_absolute(CONFIG["archive_root"])
BOOKS_SOURCE=_absolute(CONFIG["books_source"])
CALIBRE_SOURCE=_absolute(CONFIG["calibre_source"])
EXPECTED_HOST=str(CONFIG.get("expected_host","")).upper()
_src=CONFIG.get("note_inboxes",{})
if not isinstance(_src,dict) or set(_src)-{"Phone","Kindle"}:raise ValueError("Existing note indexes support Phone and Kindle slots")
NOTE_INBOXES={k:_absolute(v) for k,v in _src.items()}
STATS_DEVICES=CONFIG.get("stats_devices",{"phone":"手机","kindle":"Kindle"})
if (not isinstance(STATS_DEVICES,dict) or not 1<=len(STATS_DEVICES)<=16
    or any(not re.fullmatch(r"[a-z][a-z0-9-]{0,31}",k) or not isinstance(v,str)
           or not 1<=len(v)<=32 or any(ord(c)<32 or c=="、" for c in v) for k,v in STATS_DEVICES.items())
    or len(set(STATS_DEVICES.values()))!=len(STATS_DEVICES)):
    raise ValueError("Use unique, short stats device IDs and labels")

STATE=ARCHIVE/'.archive-state'
BOOKS=ARCHIVE/'Books'
CALIBRE=STATE/'Calibre'
OVERLAY=STATE/'Calibre-Overlay'
PHONE=STATE/'Device-Notes'/'Phone'
KINDLE=STATE/'Device-Notes'/'Kindle'
MANIFEST=STATE/'archive.sqlite'
MAIN_DATA='archive-main-data'
KINDLE_DATA='archive-kindle-data'
def key(p):return os.path.normcase(os.path.normpath(str(p)))
def provenance():
    with closing(sqlite3.connect(MANIFEST.as_uri()+'?mode=ro',uri=True,timeout=3)) as c:
        rows=c.execute('SELECT o.archive_path,s.source_kind,s.calibre_rel FROM sources s JOIN objects o USING(sha256) ORDER BY s.source_path').fetchall()
    result={}
    for archive,kind,rel in rows:
        entry=result.setdefault(key(archive),{'phone':False,'calibre':None})
        if str(kind).lower() in ('books','koreader','sync','incoming'):
            entry['phone']=True
        if rel and entry['calibre'] is None:entry['calibre']=key(rel)
    return result
