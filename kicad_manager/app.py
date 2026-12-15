"""KiCad Manager — app."""

from pathlib import Path
from tkinter import filedialog as fd
from tkinter import messagebox as mb
from tkinter import ttk
import json
import tkinter as tk
import traceback

from .common import APP_DIR, HOME, file_atomic, kid, read
from .library_tables import env_for, expand
from .storage_layout import CENTRAL_DIR, DEFAULT_WORKSPACE, WORKSPACE_MARKER, create_workspace
from .sexpr import ch, parse, v
from .widgets import bar, button


def suggestions():
    result=[];base=APP_DIR
    if (base/'kataloglar.local.json').exists() or (base/'KiCad_Parca_Katalogu/parts.sqlite').exists() or (base/CENTRAL_DIR/'parts.sqlite').exists():result.append(base)
    try:
        env,cfg=env_for(base,kid())
        for a in ch(parse(read(cfg/'sym-lib-table')),'lib'):
            if v(a,'type')!='Database':continue
            path=expand(v(a,'uri'),env,base).parent
            if (path.parent/'kataloglar.local.json').exists():result.append(path.parent)
            elif (path/'parts.sqlite').exists():result.append(path)
    except Exception:pass
    return list(dict.fromkeys(str(p) for p in result if p.is_dir()))


def launch():
    win=tk.Tk();win.withdraw()
    win.report_callback_exception=lambda t,e,b:mb.showerror('KiCad Manager',str(e) or ''.join(traceback.format_exception(t,e,b))[-1400:],parent=win)
    def start(p):
        try:
            from .catalog_store import LibraryRegistry, openbase
            from .main_window import CategoryWindow

            if (p / WORKSPACE_MARKER).is_file() and not (p / 'kataloglar.local.json').exists() and not (p / 'catalogs/default/parts.sqlite').exists():
                reg = LibraryRegistry(p)
                if reg.recovered:
                    db, dbl, reg = openbase(p)
                else:
                    reg.state = {"active": None, "libraries": {}}
                    db = dbl = None
                file_atomic(HOME / "last.json", json.dumps({"base": str(p)}).encode())
            else:
                db, dbl, reg = openbase(p)
            previous = win.winfo_children()
            geometry, minimum, title = win.geometry(), win.minsize(), win.title()
            try:
                CategoryWindow(win, db, dbl, reg, show_libraries=True)
            except Exception:
                for widget in win.winfo_children():
                    if widget not in previous:
                        widget.destroy()
                win.minsize(*minimum)
                win.geometry(geometry)
                win.title(title)
                raise
            for widget in previous:
                widget.destroy()
            win.deiconify()
        except Exception as e:mb.showerror('Çalışma alanı açılamadı',str(e),parent=win)
    bundled=APP_DIR
    preferred=None
    if (bundled/'KURULUM.txt').is_file() and any((bundled/name/'parts.sqlite').is_file() for name in (CENTRAL_DIR,'KiCad_Parca_Katalogu')):
        preferred=bundled
    try:
        p=Path(json.loads(read(HOME/'last.json'))['base'])
        if preferred is None and p.is_dir() and any((p/n).exists() for n in (WORKSPACE_MARKER,'kataloglar.local.json','parts.sqlite')):
            preferred=p
    except (OSError,ValueError,KeyError):pass
    win.title('KiCad Library Manager  •  V2.9.0 Beta 2');win.geometry('730x220')
    f=ttk.Frame(win,padding=25);f.pack(fill='both',expand=True)
    ttk.Label(f,text='Kütüphane çalışma alanı',font=('Segoe UI',17,'bold')).pack(anchor='w')
    ttk.Label(f,text='Katalog, şematik ve footprint kütüphaneleriniz için bir çalışma klasörü seçin.').pack(anchor='w',pady=10)
    opts=suggestions()
    if preferred:opts=list(dict.fromkeys([str(preferred),*opts]))
    opts=list(dict.fromkeys([*opts,str(DEFAULT_WORKSPACE)]))
    choice=tk.StringVar(value=opts[0])
    ttk.Combobox(f,textvariable=choice,values=opts).pack(fill='x',ipady=5)
    def browse():
        p=fd.askdirectory(title='Çalışma klasörünü seçin')
        if p:choice.set(p)
    def go():
        path=Path(choice.get()).expanduser()
        if path==DEFAULT_WORKSPACE and not path.exists():create_workspace(path)
        if not choice.get() or not path.is_dir():mb.showwarning('Klasör','Geçerli bir klasör seçin.');return
        if not any((path/n).exists() for n in ['kataloglar.local.json','parts.sqlite','KiCad_Parca_Katalogu/parts.sqlite','KiCad_DB_Deneme/parts.sqlite',f'{CENTRAL_DIR}/parts.sqlite']):
            create_workspace(path)
        start(path)
    t=bar(f);button(t,'Klasör seç',browse);button(t,'Çalışma alanını aç',go,side='right')
    win.deiconify();win.mainloop()
