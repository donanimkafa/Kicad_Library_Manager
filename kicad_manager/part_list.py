"""Keyboard-accessible, virtualized catalog rows."""

import tkinter as tk
from tkinter import font, ttk


class PartList(tk.Frame):
    keys = ("name", "category", "status", "id")
    titles = ("MPN / Değer", "Kategori", "Kaynaklar", "IPN")

    def __init__(self, parent, select, edit, sort):
        super().__init__(parent, bg="white")
        self.select, self.edit, self.sort = select, edit, sort
        self.items = []
        self.index = -1
        self.order = ("id", False)
        self.head = tk.Canvas(self, height=34, bg="#f3f6f7", highlightthickness=0)
        self.head.pack(fill="x")
        self.canvas = tk.Canvas(self, bg="white", highlightthickness=1, highlightbackground="white",
                                highlightcolor="#12978b", takefocus=True, width=1, height=1)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrolled)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.fonts = {key: font.Font(self, family="Segoe UI", size=size, weight=weight)
                      for key, size, weight in (("title", 11, "bold"), ("text", 10, "normal"),
                                                ("small", 9, "normal"), ("tag", 9, "bold"))}
        self.height = max(63, 3 * self.fonts["title"].metrics("linespace"))
        self.canvas.bind("<Configure>", lambda _: self.redraw())
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<Double-1>", self.double_click)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-int(e.delta / 120), "units"))
        self.canvas.configure(yscrollincrement=max(1, self.height // 3))
        for key, step in (("Up", -1), ("Down", 1), ("Home", -100000000), ("End", 100000000)):
            self.canvas.bind("<" + key + ">", lambda _, n=step: self.move(n))
        self.canvas.bind("<Return>", lambda _: self.edit() if self.index >= 0 else None)
        self.head.bind("<Button-1>", self.sort_at)
        self.head.configure(cursor="hand2")

    def positions(self):
        width = self.canvas.winfo_width()
        result = {"name": 16}
        if width >= 435:
            result["category"] = int(width * .43)
        if width >= 610:
            result["id"] = int(width * .63)
        result["status"] = width - 107
        return result

    def sort_at(self, event):
        for key, x in reversed(list(self.positions().items())):
            if event.x >= x - 8:
                self.sort(key)
                break

    def fit(self, value, width, style):
        face = self.fonts[style]
        value = str(value)
        if face.measure(value) <= width:
            return value
        low, high = 0, len(value)
        while low < high:
            mid = (low + high + 1) // 2
            if face.measure(value[:mid] + "…") <= width:
                low = mid
            else:
                high = mid - 1
        return value[:low] + "…"

    def set_rows(self, items, selected, order):
        self.items, self.order = items, order
        self.index = next((i for i, row in enumerate(items) if row[0] == selected), 0 if items else -1)
        self.canvas.configure(scrollregion=(0, 0, 0, self.height * len(items)))
        self.reveal()
        self.redraw()

    def scrolled(self, first, last):
        self.scroll.set(first, last)
        if float(first) > 0 or float(last) < 1:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right", fill="y")
        else:
            self.scroll.pack_forget()
        self.draw_rows()

    def reveal(self):
        if not self.items:
            return
        y = self.index * self.height
        top = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        if y < top or y + self.height > top + height:
            self.canvas.yview_moveto(max(0, y - max(0, height - self.height) // 2) /
                                     (self.height * len(self.items)))

    def move(self, step):
        if self.items:
            self.choose(min(max(0, self.index + step), len(self.items) - 1))
        return "break"

    def choose(self, index):
        if 0 <= index < len(self.items):
            self.index = index
            self.reveal()
            self.draw_rows()
            self.select(self.items[index][0])

    def click(self, event):
        self.canvas.focus_set()
        self.choose(int(self.canvas.canvasy(event.y) // self.height))

    def double_click(self, event):
        index = int(self.canvas.canvasy(event.y) // self.height)
        if 0 <= index < len(self.items):
            self.choose(index)
            self.edit()

    def redraw(self):
        self.head.delete("all")
        for key, x in self.positions().items():
            title = self.titles[self.keys.index(key)]
            if self.order[0] == key:
                title += "  ↓" if self.order[1] else "  ↑"
            self.head.create_text(x, 17, anchor="w", text=title, font=self.fonts["tag"], fill="#526876")
        self.draw_rows()

    def draw_rows(self):
        c = self.canvas
        c.delete("all")
        pos = self.positions()
        w, h = c.winfo_width(), self.height
        first = max(0, int(c.canvasy(0) // h))
        for i in range(first, min(len(self.items), first + c.winfo_height() // h + 3)):
            ipn, name, category, status, summary = self.items[i]
            y = i * h
            selected = self.index == i
            if selected:
                c.create_rectangle(0, y, w, y+h, fill="#e5f4ef", outline="")
                c.create_rectangle(0, y+7, 4, y+h-7, fill="#0c8576", outline="")
            c.create_line(14, y+h-1, w-12, y+h-1, fill="#e6edeb")
            available = min(x for k, x in pos.items() if k != "name") - 31
            c.create_text(16, y+h*.36, text=self.fit(name, available, "title"), anchor="w",
                          font=self.fonts["title"], fill="#152e33")
            c.create_text(16, y+h*.68, text=self.fit(summary or ipn, available, "small"), anchor="w",
                          font=self.fonts["small"], fill="#5a7075")
            if "category" in pos:
                x = pos["category"]
                c.create_text(x, y+h/2, anchor="w", text=self.fit(category, pos.get("id", pos["status"])-x-10, "text"),
                              font=self.fonts["text"], fill="#36585a")
            if "id" in pos:
                c.create_text(pos["id"], y+h/2, anchor="w", text=self.fit(ipn, pos["status"]-pos["id"]-8, "small"),
                              font=self.fonts["small"], fill="#52646d")
            good = status == "Tanımlı"
            x, cy = pos["status"], y+h/2
            color, bg = ("#197353", "#d7f0e2") if good else ("#825528", "#fcf0db")
            text = self.fit(status, 83, "small")
            length = self.fonts["small"].measure(text)
            c.create_line(x+10, cy, x+length+13, cy, width=23, capstyle="round", fill=bg)
            c.create_oval(x+4, cy-2, x+8, cy+2, fill=color, outline="")
            c.create_text(x+13, cy, anchor="w", text=text, font=self.fonts["small"], fill=color)
