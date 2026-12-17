"""Inline, scrollable property rows for the part form."""

import tkinter as tk
from tkinter import ttk


class PropertyEditor(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self._rows = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        bar = ttk.Frame(self)
        bar.grid(row=0, columnspan=2, sticky="ew", pady=(0, 3))
        self.add_button = ttk.Button(bar, text="+ Özellik ekle", command=self.add_row, padding=(7, 3))
        self.add_button.pack(side="right")
        ttk.Label(bar, text="Ek özellikler", font=("Segoe UI", 10, "bold")).pack(side="left")

        self.headings = self._line(self)
        ttk.Label(self.headings, text="Özellik adı").grid(row=0, column=0, sticky="w")
        ttk.Label(self.headings, text="Değer").grid(row=0, column=1, sticky="w")
        self.empty = ttk.Label(self, text="Tolerans, paket veya güç gibi özellikler ekleyebilirsiniz.",
                               foreground="#506578", wraplength=230)
        self.canvas = tk.Canvas(self, width=1, height=56, highlightthickness=0,
                                background=ttk.Style(self).lookup("TFrame", "background"))
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.body = ttk.Frame(self.canvas)
        window = self.canvas.create_window(0, 0, anchor="nw", window=self.body)
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))
        self.body.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.body.bind("<MouseWheel>", self._wheel)
        self._show_rows(False)

    @staticmethod
    def _line(parent):
        line = ttk.Frame(parent)
        line.columnconfigure(0, weight=2, uniform="field")
        line.columnconfigure(1, weight=3, uniform="field")
        return line

    def _show_rows(self, present):
        if present:
            self.empty.grid_remove()
            self.headings.grid(row=1, column=0, sticky="ew")
            self.canvas.grid(row=2, column=0, sticky="nsew")
            self.scroll.grid(row=2, column=1, sticky="ns")
        else:
            self.headings.grid_remove()
            self.canvas.grid_remove()
            self.scroll.grid_remove()
            self.empty.grid(row=1, columnspan=2, sticky="w")

    def rows(self):
        """Keep partial edits and duplicate names intact until form validation."""
        return tuple((name.get(), value.get()) for name, value in self._rows)

    def set_rows(self, rows):
        for name, _ in self._rows:
            name.master.destroy()
        self._rows.clear()
        for name, value in rows:
            self._append(name, value)
        self._show_rows(bool(self._rows))
        self.canvas.yview_moveto(0)

    def add_row(self, name="", value=""):
        self._append(name, value)
        self._show_rows(True)
        self.update_idletasks()
        self.canvas.yview_moveto(1)
        self._rows[-1][0].focus_set()

    def _append(self, name, value):
        line = self._line(self.body)
        line.pack(fill="x", pady=2)
        pair = (ttk.Entry(line, width=1), ttk.Entry(line, width=1))
        self._rows.append(pair)
        for column, (entry, text) in enumerate(zip(pair, (name, value))):
            entry.grid(row=0, column=column, sticky="ew", padx=(0, 5))
            entry.insert(0, text)
        remove = ttk.Button(line, text="Sil", width=3, padding=(5, 2), command=lambda: self._remove(pair))
        remove.grid(row=0, column=2)
        if len(self._rows) == 1:
            self.headings.columnconfigure(2, minsize=remove.winfo_reqwidth())
        for widget in (line, *pair, remove):
            widget.bind("<MouseWheel>", self._wheel)
            widget.bind("<FocusIn>", lambda _: self._reveal(line))

    def _remove(self, pair):
        self._rows.remove(pair)
        pair[0].master.destroy()
        if not self._rows:
            self._show_rows(False)
            self.add_button.focus_set()

    def _wheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _reveal(self, line):
        """Tab navigation must also bring the focused row into view."""
        top = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        y = line.winfo_y()
        bottom = y + line.winfo_height()
        if y < top or bottom > top + height:
            offset = y if y < top else bottom - height
            self.canvas.yview_moveto(offset / self.body.winfo_height())
