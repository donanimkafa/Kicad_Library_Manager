"""Tk workspace for standalone symbol libraries."""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .sexpr import field
from .symbol_library import FIELDS, SymbolLibrary


TYPES = [("KiCad sembol kütüphanesi", "*.kicad_sym")]
LABELS = ("Referans öneki", "Değer", "Footprint", "Veri sayfası", "Açıklama")


def symbol_workspace(parent, initial_dir=None, path=None):
    library = SymbolLibrary(path) if path else None
    win = tk.Toplevel(parent)
    win.title("KiCad sembol kütüphanesi")
    win.geometry("780x480")
    body = ttk.Frame(win, padding=12)
    body.pack(fill="both", expand=True)
    path_label = tk.StringVar(win, str(library.path) if library else "Bir .kicad_sym dosyası açın veya oluşturun.")

    def choose(create=False):
        nonlocal library
        if create:
            path = filedialog.asksaveasfilename(parent=win, title="Yeni sembol kütüphanesi",
                                                filetypes=TYPES, defaultextension=".kicad_sym",
                                                confirmoverwrite=False, initialdir=initial_dir)
        else:
            path = filedialog.askopenfilename(parent=win, filetypes=TYPES, initialdir=initial_dir)
        if path:
            try:
                library = SymbolLibrary.create(path) if create else SymbolLibrary(path)
            except FileExistsError:
                messagebox.showwarning("Dosya zaten var", "Yeni bir ad seçin veya mevcut dosyayı Kütüphane aç ile açın.", parent=win)
                return
            path_label.set(str(library.path))
            refresh()

    toolbar = ttk.Frame(body)
    toolbar.pack(fill="x")
    ttk.Button(toolbar, text="Kütüphane aç", command=choose).pack(side="left")
    ttk.Button(toolbar, text="Yeni .kicad_sym", command=lambda: choose(True)).pack(side="left")
    ttk.Label(body, textvariable=path_label, wraplength=730).pack(anchor="w", pady=8)
    table = ttk.Treeview(body, columns=("name", "value", "description"), show="headings", selectmode="browse")
    for col, label in zip(table["columns"], ("Sembol", "Değer", "Açıklama")):
        table.heading(col, text=label)
    scroll = ttk.Scrollbar(body, command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    actions = ttk.Frame(body)
    actions.pack(side="bottom", fill="x", pady=6)
    scroll.pack(side="right", fill="y")
    table.pack(fill="both", expand=True)

    def refresh(selected=None):
        table.delete(*table.get_children())
        for name in sorted(library.symbols, key=str.casefold):
            node = library.symbols[name]
            table.insert("", "end", iid=name, values=(name, field(node, "Value"), field(node, "Description")))
        if selected:
            table.selection_set(selected)
            table.see(selected)
        states()

    def dialog(title):
        window = tk.Toplevel(win)
        window.title(title)
        window.transient(win)
        window.grab_set()
        return window

    def form(existing=None):
        window = dialog("Sembol özellikleri" if existing else "Yeni sembol")
        entries = {}
        for i, (key, label) in enumerate(zip(("name", *FIELDS), ("Sembol adı", *LABELS))):
            value = (existing if key == "name" else field(library.symbols[existing], key)) if existing else ""
            if not existing and key == "Reference":
                value = "U"
            ttk.Label(window, text=label).grid(row=i, column=0, sticky="w", padx=8)
            entry = ttk.Entry(window, width=44)
            entry.insert(0, value)
            entry.grid(row=i, column=1, padx=8, pady=4)
            entries[key] = entry
        if existing:
            entries["name"].state(["readonly"])
        def save():
            name = entries["name"].get()
            values = {key: entries[key].get() for key in FIELDS}
            if existing:
                library.update(existing, values)
            else:
                values["Value"] = values["Value"] or name
                library.add(name, values)
            window.destroy()
            refresh(name)
        ttk.Button(window, text="Kaydet", command=save).grid(row=6, column=1, sticky="e", padx=8, pady=8)

    def import_symbol():
        path = filedialog.askopenfilename(parent=win, title="Kaynak sembol kütüphanesi", filetypes=TYPES)
        if not path:
            return
        source = SymbolLibrary(path)
        window = dialog("İçe aktarılacak sembolü seçin")
        names = tk.Listbox(window, width=55, height=20, exportselection=False)
        names.pack(fill="both", expand=True)
        for name in sorted(source.symbols, key=str.casefold):
            names.insert("end", name)
        def transfer():
            if names.curselection():
                name = names.get(names.curselection()[0])
                library.import_symbol(source, name)
                window.destroy()
                refresh(name)
        ttk.Button(window, text="Seçileni içe aktar", command=transfer).pack(pady=5)

    def remove():
        name = table.selection()[0]
        if messagebox.askyesno("Sembolü kaldır", f"{name} bu dosyadan kaldırılsın mı?", parent=win):
            library.remove(name)
            refresh()

    buttons = []
    for label, command in (("Sembol ekle", form), ("Başka kütüphaneden al", import_symbol),
                           ("Özellikleri düzenle", lambda: form(table.selection()[0])), ("Kaldır", remove)):
        btn = ttk.Button(actions, text=label, command=command)
        btn.pack(side="left", padx=(0, 4))
        buttons.append(btn)
    def states(event=None):
        for index, btn in enumerate(buttons):
            enabled = library and (index < 2 or table.selection())
            btn.state(["!disabled" if enabled else "disabled"])
    table.bind("<<TreeviewSelect>>", states)
    if library:
        refresh()
    else:
        states()
    return win
