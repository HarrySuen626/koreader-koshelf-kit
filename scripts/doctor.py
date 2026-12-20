"""Read-only deployment check."""
from pathlib import Path
import sys, sqlite3
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    from KoShelf_Archive_Config import ARCHIVE, BOOKS_SOURCE, CALIBRE_SOURCE, CONFIG_PATH, NOTE_INBOXES, STATS_DEVICES, STATE
except (OSError,ValueError) as exc:
    raise SystemExit(f"Local config could not be loaded: {exc}")
home=Path(__file__).resolve().parents[1]
for label,path in (("configuration",CONFIG_PATH),("KoShelf",home/"app"/"koshelf.exe"),
                   ("archive",ARCHIVE),("source books",BOOKS_SOURCE),
                   ("Calibre",CALIBRE_SOURCE/"metadata.db"),("relay",home/"Progress-Relay")):
    print(f"{label}: {'OK' if path.exists() else 'not found'}")
for k,p in NOTE_INBOXES.items():
    print(f"note inbox {k}: {'OK' if p.is_dir() else 'not found'}")
for k in STATS_DEVICES:
    f=home/"Progress-Relay"/f"reading-stats-{k}-v1.tsv"
    print(f"stats {k}: {'received' if f.is_file() else 'awaiting first snapshot'}")
db=STATE/"reading-stats-events.sqlite"
if db.is_file():
    with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as c:
        for k,n in c.execute("select device,count(*) from events group by device"):
            if k in STATS_DEVICES: print(f"ingested {k}: {n} recorded intervals")
