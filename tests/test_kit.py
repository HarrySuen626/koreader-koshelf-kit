"""Synthetic Windows deployment smoke check. Never touches the running library."""
from pathlib import Path
from contextlib import closing
import datetime as dt,json,os,sqlite3,sys,tempfile,time,unittest
HOME=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HOME))
class KitTest(unittest.TestCase):
    def test_archive_dedupe_and_relay(self):
        with tempfile.TemporaryDirectory(prefix="koshelf-kit-") as temp:
            root=Path(temp).resolve()
            src=root/"source";src.mkdir()
            cal=root/"calibre";cal.mkdir()
            archived=root/"archive"; local=root/"config.json"
            data=root/"archive-main-data";data.mkdir()
            relay=root/"Progress-Relay";relay.mkdir()
            note={"archive_root":str(archived),"books_source":str(src),"calibre_source":str(cal),"stats_devices":{"phone":"Phone","kindle":"Kindle","tablet-2":"Tablet"}}
            local.write_text(json.dumps(note),encoding="utf-8")
            os.environ["KOSHELF_KIT_CONFIG"]=str(local)
            from KoShelf_Archive_Import import run
            from KoShelf_Archive_Reading_Stats import capture
            state=archived/".archive-state"
            book=src/"sample.txt";book.write_text("Synthetic reading fixture.",encoding="utf-8")
            other=src/"same-content.txt";other.write_bytes(book.read_bytes())
            for f in (book,other):os.utime(f,(time.time()-80,time.time()-80))
            a=run(archived,src,cal,root/"no-previous-db.sqlite")
            self.assertEqual((a["total"],a["errors"]),(1,0))
            book.unlink(); other.unlink()
            self.assertEqual(run(archived,src,cal,root/"no-previous-db.sqlite")["total"],1)
            with closing(sqlite3.connect(state/"archive.sqlite")) as c:
                p,d=c.execute("select archive_path,sha256 from objects").fetchone()
            import shutil
            self.assertTrue(Path(p).is_file())
            h="a"*32
            with closing(sqlite3.connect(data/"library.sqlite")) as c,c:
                c.execute("create table library_items(file_path,partial_md5_checksum,content_type,document_state,is_archived)")
                c.execute("insert into library_items values(?,?,'book','present',0)",(p,h))
            start=int(time.time()-1000)
            for device,offset,duration in (("phone",0,60),("kindle",30,60),("tablet-2",100,15)):
                f=relay/f"reading-stats-{device}-v1.tsv"
                f.write_text(f"koreader-reading-times-v1\t{device}\n{h}\t{start+offset}\t{duration}\n",encoding="ascii")
            a=capture(root,state); self.assertEqual(a,capture(root,state))
            self.assertEqual(a["events"],3)
            stats=json.loads((state/"reading-statistics.json").read_text(encoding="utf-8"))
            self.assertEqual(stats[d]["seconds"],105)
            self.assertEqual(stats[d]["sources"],"Phone、Kindle、Tablet")
            (relay/"reading-stats-phone-v1.tsv").unlink()
            self.assertEqual(capture(root,state)["events"],3)
            stats=json.loads((state/"reading-statistics.json").read_text(encoding="utf-8"))
            self.assertEqual(stats[d]["seconds"],105)
if __name__=="__main__":unittest.main()
