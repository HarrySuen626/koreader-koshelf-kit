from pathlib import Path
import os, subprocess
from KoShelf_Archive_Config import BOOKS, KINDLE, KINDLE_DATA, OVERLAY
root=Path(__file__).resolve().parent
env={k:v for k,v in os.environ.items() if not k.upper().startswith('KOSHELF_')}
raise SystemExit(subprocess.call([str(root/'app'/'koshelf.exe'),'serve','--bind-address','127.0.0.1','--port','18768',
    '--library-path',str(BOOKS),'--docsettings-path',str(KINDLE),'--hashdocsettings-path',str(OVERLAY),
    '--data-path',str(root/KINDLE_DATA),'--include-unread','--archive-enabled','false'],
    cwd=root,env=env,creationflags=subprocess.CREATE_NO_WINDOW))