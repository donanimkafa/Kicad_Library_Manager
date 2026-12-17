"""The shared part editor backed by a KiCad library file."""

from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk, StringVar, Canvas

from .catalog_ui import CatalogWindow
from .custom_properties import validate_properties
from .kicad_assets import footprint_geometry, footprint_model
from .native_parts import NativeParts
from .previews import render_model_pose
from .supplier_fields import matching_parts
from .symbol_library import SymbolLibrary


class NativePartWindow(CatalogWindow):
    def __init__(self, window, path, close, *, on_jlc=None):
        self.store = NativeParts(path)
        self.pose_draft = self.pose_editor = None
        super().__init__(window, None, path, None, on_back=close, back_label="Geri", library_name=path.stem,
                         on_jlc=on_jlc)

    def form_state(self):
        return (*super().form_state(), self.pose_draft)

    def build_model_editor(self, page, row):
        controls = ttk.Frame(page)
        controls.grid(row=row, columnspan=3, sticky="ew")
        self.align_button = ttk.Button(controls, text="3B hizala", command=self.align_model)
        self.align_button.pack(side="left", padx=(0, 6))
        for key in ("footprint", "model_3d"):
            self.fields[key].trace_add("write", self.reset_pose)
        ttk.Button(controls, text="Model ekle", command=self.append_model).pack(side="left")
        ttk.Button(controls, text="Tümünü temizle", command=self.clear_models).pack(side="left")
        ttk.Label(page, text="Boş bırakılan model bağlantıları kaydedilirken kaldırılır.").grid(
            row=row + 1, columnspan=3, sticky="w")
        holder = ttk.Frame(page)
        holder.grid(row=row + 2, columnspan=3, sticky="nsew")
        page.rowconfigure(row + 2, weight=1)
        canvas = self.model_canvas = Canvas(holder, width=1, height=100, highlightthickness=0)
        scroll = ttk.Scrollbar(holder, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self.model_rows = ttk.Frame(canvas)
        item = canvas.create_window(0, 0, window=self.model_rows, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        self.model_rows.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        self.model_rows.columnconfigure(1, weight=1)
        self.extra_models = []

    def reset_pose(self, *_):
        self.pose_draft = None

    def align_model(self):
        from .model_pose_ui import ModelPoseEditor

        if self.pose_editor is not None or self.picker is not None:
            return
        key = self.selected
        row = self.store.records.get(key)

        def current():
            return (self.selected == key and self.store.records.get(key) is row and
                    "footprint" not in self.picked_libraries and
                    all(self.fields[k].get().strip() == row[k] for k in ("footprint", "model_3d")))

        if not row or not current():
            self.status.set("Önce footprint ve 3B model bağlantısını kaydedin.")
            return
        try:
            footprint, model, original = self.store.model_for_alignment(key)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return

        def render(pose, view):
            return render_model_pose(footprint, model, pose, view)

        def finish(pose):
            self.pose_editor = None
            self.body.pack(fill="both", expand=True)
            if pose is None:
                return
            if not current():
                self.status.set("Footprint veya 3B model değişti. Hizalama iptal edildi.")
                return
            self.pose_draft = pose if pose != original else None
            self.status.set("İlk modelin hizalamasını footprint'e yazmak için Kaydet’e basın."
                            if self.pose_draft else "Kayıtlı hizalama korundu.")

        self.pose_editor = ModelPoseEditor(self.body.master, model.name, self.pose_draft or original,
                                           render, finish, original_pose=original)
        self.body.pack_forget()
        self.pose_editor.pack(fill="both", expand=True)

    def append_model(self):
        self.add_model()
        self.model_canvas.update_idletasks()
        self.model_canvas.yview_moveto(1)

    def add_model(self, value=""):
        index = len(self.extra_models)
        var = StringVar(self.model_rows, value=value)
        self.extra_models.append(var)
        ttk.Label(self.model_rows, text=f"3B model {index + 2}").grid(row=index, column=0)
        ttk.Entry(self.model_rows, textvariable=var).grid(row=index, column=1, sticky="ew")
        def browse():
            path = filedialog.askopenfilename(parent=self.window, filetypes=[("3B", "*.step *.stp *.wrl"), ("Tümü", "*")])
            if path:
                var.set(path)
        ttk.Button(self.model_rows, text="Gözat", command=browse).grid(row=index, column=2)

    def clear_models(self):
        self.fields["model_3d"].set("")
        for var in self.extra_models:
            var.set("")

    def reset_models(self, models=()):
        if not hasattr(self, "model_rows"):
            return
        for child in self.model_rows.winfo_children():
            child.destroy()
        self.extra_models.clear()
        self.original_extras = tuple(models)
        self.model_canvas.yview_moveto(0)
        for model in self.original_extras:
            self.add_model(model)

    def apply_footprint(self, directory, selection, *, entry=None):
        super().apply_footprint(directory, selection, entry=entry)
        if not entry or self.store.symbols:
            return
        # A replacement drawing can have its own extra models and transforms.
        # Keep any paths the user has already edited in the draft.
        if tuple(var.get() for var in self.extra_models) != self.original_extras:
            return
        try:
            nodes = footprint_geometry(directory, entry.physical_ref)
        except (OSError, ValueError, IndexError):
            return
        models = [node[1] for node in nodes if isinstance(node, list) and len(node) > 1
                  and node[0] == "model" and isinstance(node[1], str)]
        self.reset_models(models[1:])

    def supplier_matches(self, field, product):
        return matching_parts(self.store.records.items(), field, product)

    def refresh(self, *_):
        needle = self.search.get().casefold()
        self.table.delete(*self.table.get_children())
        for key, row in self.store.records.items():
            if any(needle in str(value).casefold() for value in (key, *row.values())):
                name = key if self.store.symbols else Path(key).stem
                self.table.insert("", "end", iid=key, values=(name, "", row["resistance"], row["mpn"], row["lcsc"]))
        if self.selected and self.table.exists(self.selected):
            self.table.selection_set(self.selected)
        elif self.selected:
            self.clear()
            self.original_record = None
            self.status.set("Seçili parça listede görünmediği için seçim temizlendi.")


    def load_selection(self, _event):
        keys = self.table.selection()
        if not keys or keys[0] == self.selected:
            return
        self.reset_picks()
        self.selected = keys[0]
        row = self.store.records[self.selected]
        self.ipn.set(self.selected if self.store.symbols else Path(self.selected).stem)
        self.id_entry.state(["!readonly" if self.store.symbols else "readonly"])
        self.load_properties(row.get("custom_properties", {}).items())
        for key, var in self.fields.items():
            var.set(row.get(key, ""))
        if self.store.symbols and not row["model_3d"] and row["footprint"]:
            # Earlier JLC imports stored the model on the footprint only.
            model = footprint_model(self.store.path.parent.parent / "footprints", row["footprint"])
            if isinstance(model, str):
                self.fields["model_3d"].set(model)
        self.reset_models(row.get("models", ())[1:])
        self.clean_state = self.form_state()
        self.status.set(self.ipn.get())

    def duplicate(self):
        super().duplicate()
        self.reset_pose()
        self.copying = True
        self.ipn.set("")
        self.id_entry.state(["!readonly"])

    def clear(self):
        super().clear()
        self.copying = False
        self.reset_models()
        self.clean_state = self.form_state()

    def save(self):
        values = {key: var.get().strip() for key, var in self.fields.items()}
        if self.pose_draft is not None:
            values["model_pose"] = self.pose_draft
        if hasattr(self, "extra_models") and (self.selected or self.extra_models):
            values["models"] = [values["model_3d"], *(var.get().strip() for var in self.extra_models)]
        name = self.ipn.get().strip()
        if not self.selected:
            name = name or values["mpn"] or values["resistance"]
        kind = self.store.kind
        choice = self.picked_libraries.get(kind)
        if choice and choice.ref != values[kind]:
            choice = None
        if choice and kind == "footprint" and values["model_3d"] == self.auto_model:
            # Retain relative sources until the store copies them into the workspace.
            original = footprint_model(choice.library.parent, choice.physical_ref)
            if original and "${" not in original and not Path(original).is_absolute():
                values["model_3d"] = original
                if "models" in values:
                    values["models"][0] = original
        if choice and self.selected:
            current_name = self.store.records[self.selected][kind].partition(":")[2]
            if choice.library.resolve() == self.store.path.resolve() and choice.name == current_name:
                choice = None
                values[kind] = self.store.records[self.selected][kind]
            elif not messagebox.askyesno("Çizimi değiştir",
                    f"{name} çizimi {choice.ref} ile değiştirilsin mi?\nKaynak kütüphane · {choice.library}",
                    parent=self.window, default=messagebox.NO):
                return
        try:
            if self.property_editor:
                values["custom_properties"] = validate_properties(self.property_editor.rows())
            key = self.store.save(self.selected, name, values, duplicate=self.copying and self.selected is None,
                                  choice=choice)
        except (ValueError, OSError) as error:
            messagebox.showerror("Kayıt hatası", str(error), parent=self.window)
            return
        renamed = self.selected and self.selected != key
        self.selected = None
        self.search.set("")
        self.table.selection_set(key)
        self.load_selection(None)
        self.status.set(f"{name} kaydedildi." + (" Mevcut projelerdeki eski sembol bağlantılarını kontrol edin."
                                                if renamed else ""))

    def delete_part(self):
        selection = self.table.selection()
        if not selection:
            self.status.set("Silmek için listeden bir parça seç.")
            return
        self.load_selection(None)
        key = selection[0]
        if messagebox.askyesno("Parçayı kaldır", f"{key} kaldırılsın mı?", parent=self.window):
            try:
                self.store.remove(key)
            except (ValueError, OSError) as error:
                messagebox.showerror("Parça kaldırılamadı", str(error), parent=self.window)
                return
            self.clear()
            self.refresh()

    def import_native(self):
        symbol = self.store.symbols
        ext = ".kicad_sym" if symbol else ".kicad_mod"
        chosen = filedialog.askopenfilename(parent=self.window, filetypes=[("KiCad", "*" + ext)])
        if not chosen:
            return
        source = Path(chosen)
        if symbol:
            lib = SymbolLibrary(source)
            class Choose(simpledialog.Dialog):
                def body(dialog, frame):
                    dialog.choice = ttk.Combobox(frame, values=sorted(lib.symbols), state="readonly", width=48)
                    dialog.choice.pack()
                    if lib.symbols:
                        dialog.choice.current(0)
                    return dialog.choice
                def apply(dialog):
                    dialog.result = dialog.choice.get()
            name = Choose(self.window, title="İçe aktarılacak sembol").result
            if not name:
                return
            symbol.import_symbol(lib, name)
            self.store.reload()
        else:
            try:
                name = self.store.import_footprint(source)
            except (OSError, ValueError) as error:
                messagebox.showerror("Footprint içe aktarılamadı", str(error), parent=self.window)
                return
        self.search.set("")
        self.table.selection_set(name)
        self.load_selection(None)

class PartEditorPanel(ttk.Frame):
    """A part editor hosted by the current page, without a separate Tk window."""

    def __init__(self, parent, database, dbl, on_close, *, category=None, ipn=None,
                 supplier=None, library_name=None, read_only=False, on_jlc=None, registry=None):
        super().__init__(parent)
        self.on_close = on_close
        try:
            if database.suffix.lower() in (".pretty", ".kicad_sym"):
                self.view = NativePartWindow(self, database, self.close, on_jlc=on_jlc)
            else:
                self.view = CatalogWindow(self, database, dbl, category, on_back=self.close,
                                          back_label="Geri", library_name=library_name, read_only=read_only,
                                          on_jlc=on_jlc)
            view = self.view
            view.registry = registry
            if ipn and view.table.exists(ipn):
                view.table.selection_set(ipn)
                view.table.see(ipn)
                view.load_selection(None)
            if supplier:
                view.receive_product(*supplier)
        except Exception:
            self.destroy()
            raise

    def close(self):
        if getattr(self.view, "pose_editor", None) is not None:
            return False
        if self.view.form_state() != self.view.clean_state and not messagebox.askyesno(
                "Kaydedilmemiş değişiklikler", "Değişiklikler kaydedilmeden çıkılsın mı?",
                parent=self.winfo_toplevel(), default=messagebox.NO):
            return False
        self.destroy()
        self.on_close()
        return True
