"""Category selection and optional editing before a project part transfer."""

from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from .geometry import safe_model
from .widgets import gridview


EDIT_FIELDS = (
    ("maker", "Üretici"), ("mpn", "MPN"), ("lcsc", "LCSC"),
    ("mouser", "Mouser"), ("digikey", "DigiKey"), ("part_code", "Parça kodu"),
    ("datasheet", "Datasheet"), ("description", "Açıklama"),
    ("voltage", "Gerilim (V)"), ("tolerance", "Tolerans (%)"),
    ("power", "Güç (W)"), ("dielectric", "Dielektrik"), ("tcr", "TCR"),
    ("pins", "Pin sayısı"), ("pitch", "Pitch (mm)"), ("locking", "Kilit"),
)


@dataclass
class PartEdit:
    values: dict
    model: Path | None

    def apply(self, row):
        row.data.update(self.values)
        if self.model != row.model_override:
            row.model_override = self.model
            row.apply_model = self.model is not None
            if self.model is not None:
                row.links["fp"] = ""


class TransferDialog(tk.Toplevel):
    def __init__(self, parent, rows, categories, on_transfer, *, hidden_count=0):
        super().__init__(parent)
        self.rows = rows
        self.on_transfer = on_transfer
        self.edits = {}
        self.edit_index = None
        self.title("Veritabanına aktar")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.bind("<Escape>", lambda event: self.destroy())

        self.content = ttk.Frame(self, padding=16)
        self.content.pack(fill="both", expand=True)
        summary = (f"{', '.join(rows[0].refs)[:42]}  ·  {rows[0].data['resistance']}"
                   if len(rows) == 1 else f"{len(rows)} parça grubu aynı kategoriye aktarılacak.")
        ttk.Label(self.content, text=summary, wraplength=380).pack(anchor="w", pady=(0, 10))
        if hidden_count:
            ttk.Label(
                self.content,
                text=f"Bu aktarım yalnız görünen işaretleri kapsar. {hidden_count} işaret filtre dışında.",
                wraplength=380,
            ).pack(anchor="w", pady=(0, 10))
        ttk.Label(self.content, text="Hangi kategoriye aktarılsın?").pack(anchor="w")
        suggested = {row.category for row in rows}
        initial = next(iter(suggested)) if len(suggested) == 1 else ""
        self.category = tk.StringVar(self, initial)
        self.category_box = ttk.Combobox(self.content, textvariable=self.category, values=categories, width=36)
        self.category_box.pack(fill="x", pady=(4, 2))
        ttk.Label(self.content, text="Listeden seç veya yeni kategori adı yaz.").pack(anchor="w")
        self.copy_globals = tk.BooleanVar(self, False)
        ttk.Checkbutton(self.content, text="Seçilen global dosyaları merkeze bir kez al",
                        variable=self.copy_globals).pack(anchor="w", pady=(8, 0))
        self.error = tk.StringVar(self)
        self.error_label = ttk.Label(self.content, textvariable=self.error, foreground="#a12622", wraplength=400)
        self.error_label.pack(anchor="w", pady=(4, 0))
        buttons = ttk.Frame(self.content)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="İptal", command=self.destroy).pack(side="left")
        ttk.Button(buttons, text="Aktarımı incele", command=self.submit, style="KPM.TButton").pack(side="right")
        ttk.Button(buttons, text="Bilgileri düzenle", command=self.show_editor).pack(side="right", padx=6)
        self.grab_set()
        self.category_box.focus_set()

    def valid_category(self):
        category = self.category.get().strip()
        if not category or len(category) > 100:
            self.error.set("1–100 karakterden oluşan bir kategori adı gir.")
            self.category_box.focus_set()
            return ""
        self.error.set("")
        return category

    def show_editor(self):
        if self.edit_index is not None or not self.valid_category():
            return
        self.editor = ttk.LabelFrame(self.content, text="Parça bilgileri", padding=10)
        self.editor.pack(fill="both", expand=True, pady=(12, 0), before=self.error_label)
        self.editor.columnconfigure((1, 3), weight=1)
        self.part_choices = ttk.Combobox(self.editor, state="readonly", values=[
            f"{index + 1}. {', '.join(row.refs)[:45]}  ·  {row.data['resistance']}"
            for index, row in enumerate(self.rows)
        ])
        self.part_choices.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self.part_choices.bind("<<ComboboxSelected>>", self.switch_part)
        self.inputs = {}
        for index, (key, label) in enumerate(EDIT_FIELDS):
            line, column = 1 + index // 2, 2 * (index % 2)
            ttk.Label(self.editor, text=label).grid(row=line, column=column, sticky="w", padx=(0, 6))
            variable = tk.StringVar(self)
            self.inputs[key] = variable
            ttk.Entry(self.editor, textvariable=variable, width=24).grid(
                row=line, column=column + 1, sticky="ew", padx=(0, 10), pady=2,
            )
        self.model = tk.StringVar(self)
        ttk.Label(self.editor, text="3D model").grid(row=9, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(self.editor, textvariable=self.model).grid(row=9, column=1, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(self.editor, text="Gözat", command=self.browse_model).grid(row=9, column=3, sticky="e", pady=(6, 0))
        self.load_part(0)

    def browse_model(self):
        path = filedialog.askopenfilename(
            parent=self, title="3D model seç",
            filetypes=[("3D model", "*.step *.stp *.wrl *.glb *.iges *.igs *.stl")],
        )
        if path:
            self.model.set(path)

    def load_part(self, index):
        row = self.rows[index]
        edit = self.edits.get(index, PartEdit(row.data, row.model_override))
        self.edit_index = index
        self.part_choices.current(index)
        for key, variable in self.inputs.items():
            variable.set(edit.values.get(key, ""))
        self.model.set(str(edit.model or ""))

    def save_draft(self):
        if self.edit_index is None:
            return True
        text = self.model.get().strip()
        path = Path(text) if text else None
        if path is not None and not safe_model(path):
            self.error.set("Seçilen 3D model dosyası okunamıyor.")
            return False
        self.edits[self.edit_index] = PartEdit(
            {key: variable.get().strip() for key, variable in self.inputs.items()}, path,
        )
        self.error.set("")
        return True

    def switch_part(self, _event):
        index = self.part_choices.current()
        if index < 0:
            return
        if self.save_draft():
            self.load_part(index)
        else:
            self.part_choices.current(self.edit_index)

    def submit(self):
        category = self.valid_category()
        if not category or not self.save_draft():
            return
        copy_globals = self.copy_globals.get()
        self.destroy()
        self.on_transfer(category, self.edits, copy_globals)


class ReviewDialog(tk.Toplevel):
    def __init__(self, parent, rows, plans, on_confirm):
        super().__init__(parent)
        self.rows, self.plans, self.on_confirm = rows, plans, on_confirm
        self.confirmed = set()
        self.title("Aktarımı incele")
        self.transient(parent.winfo_toplevel())
        self.geometry(f"{min(1210, self.winfo_screenwidth()-64)}x{min(520, self.winfo_screenheight()-80)}")
        self.bind("<Escape>", lambda _: self.destroy())
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        self.status = tk.StringVar(self)
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=(0, 8))
        actions = ttk.Frame(frame)
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(actions, text="İptal", command=self.destroy).pack(side="left")
        self.confirm_button = ttk.Button(actions, text="Aktar / eşleştir", command=self.submit, style="KPM.TButton")
        self.confirm_button.pack(side="right")
        ttk.Button(actions, text="Seçili onayı değiştir", command=self.toggle_selection).pack(side="right", padx=6)
        self.detail = tk.StringVar(self, "Ayrıntı için satır seç. Onarım veya farklı çizim için sol kutuyu işaretle.")
        ttk.Label(frame, textvariable=self.detail, wraplength=1050).pack(side="bottom", anchor="w", pady=(6, 0))
        self.table = gridview(frame, ["Onay","Ref","Veritabanı","Sembol","Footprint","3D","Gerekçe"],
                              [55,75,155,235,235,105,270], 9)
        self.table.tag_configure("repair", background="#fff2d8")
        self.table.tag_configure("blocked", foreground="#9c2920")
        for index, (row, plan) in enumerate(zip(rows, plans)):
            mode = "blocked" if plan.mode == "blocked" else "repair" if plan.requires_review else ""
            mark = "☐" if mode == "repair" else "—"
            self.table.insert("", "end", iid=str(index), values=(mark, *plan.labels(row)), tags=(mode,))
        self.table.bind("<Button-1>", self.click)
        self.table.bind("<space>", lambda _: self.toggle_selection() or "break")
        self.table.bind("<<TreeviewSelect>>", self.show_detail)
        self.update_summary()
        self.grab_set()

    def show_detail(self, _event=None):
        selection = self.table.selection()
        if selection:
            plan = self.plans[int(selection[0])]
            reason = plan.reason or " / ".join(plan.conflicts)
            if plan.mode == "repair":
                names = {"symbol": "sembol", "footprint": "footprint"}
                reason = f"{plan.ipn} · Eksik bağlantılar güncellenecek: " + ", ".join(
                    names[key] for key in plan.repair_fields
                ) + (f" · {reason}" if reason else "")
            elif plan.conflicts:
                reason += " · Onaylarsan projedeki çizim ayrı bir kayıt olarak saklanır."
            self.detail.set(reason)

    def click(self, event):
        item = self.table.identify_row(event.y)
        if item and self.table.identify_column(event.x) == "#1":
            self.table.selection_set(item)
            self.toggle_selection()
            return "break"

    def toggle_selection(self):
        for item in self.table.selection():
            index = int(item)
            plan = self.plans[index]
            if plan.mode != "blocked" and plan.requires_review:
                self.confirmed.symmetric_difference_update({index})
                self.table.set(item, 0, "☑" if index in self.confirmed else "☐")
        self.update_summary()

    def eligible(self):
        return [index for index, plan in enumerate(self.plans)
                if plan.mode != "blocked" and (not plan.requires_review or index in self.confirmed)]

    def update_summary(self):
        ready = len(self.eligible())
        self.status.set(f"{ready} grup hazır · {len(self.rows)-ready} grup incelemede")
        self.confirm_button.state(["!disabled" if ready else "disabled"])

    def submit(self):
        eligible = self.eligible()
        if eligible:
            self.destroy()
            self.on_confirm(eligible, self.confirmed)
