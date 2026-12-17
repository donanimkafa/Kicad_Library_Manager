"""Keyboard-accessible, virtualized catalog rows."""

import tkinter as tk
from tkinter import font, ttk


class PartList(tk.Frame):
    keys = ("name", "category", "status", "id")
    titles = ("Parça adı / MPN", "Kategori", "Kaynaklar", "IPN")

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

    def is_selected(self, index):
        return self.index == index

    def name_offset(self, row, y):
        return 16

    def badge_colors(self, status):
        return ("#197353", "#d7f0e2") if status == "Tanımlı" else ("#825528", "#fcf0db")

    def draw_rows(self):
        c = self.canvas
        c.delete("all")
        pos = self.positions()
        w, h = c.winfo_width(), self.height
        first = max(0, int(c.canvasy(0) // h))
        for i in range(first, min(len(self.items), first + c.winfo_height() // h + 3)):
            ipn, name, category, status, summary = self.items[i]
            if isinstance(ipn, tuple):
                ipn = ipn[1]
            y = i * h
            selected = self.is_selected(i)
            if selected:
                c.create_rectangle(0, y, w, y+h, fill="#e5f4ef", outline="")
                c.create_rectangle(0, y+7, 4, y+h-7, fill="#0c8576", outline="")
            c.create_line(14, y+h-1, w-12, y+h-1, fill="#e6edeb")
            left = self.name_offset(self.items[i], y)
            available = max(0, min(x for k, x in pos.items() if k != "name") - left - 15)
            c.create_text(left, y+h*.36, text=self.fit(name, available, "title"), anchor="w",
                          font=self.fonts["title"], fill="#152e33")
            c.create_text(left, y+h*.68, text=self.fit(summary or ipn, available, "small"), anchor="w",
                          font=self.fonts["small"], fill="#5a7075")
            if "category" in pos:
                x = pos["category"]
                c.create_text(x, y+h/2, anchor="w", text=self.fit(category, pos.get("id", pos["status"])-x-10, "text"),
                              font=self.fonts["text"], fill="#36585a")
            if "id" in pos:
                c.create_text(pos["id"], y+h/2, anchor="w", text=self.fit(ipn, pos["status"]-pos["id"]-8, "small"),
                              font=self.fonts["small"], fill="#52646d")
            x, cy = pos["status"], y+h/2
            color, bg = self.badge_colors(status)
            text = self.fit(status, 83, "small")
            length = self.fonts["small"].measure(text)
            c.create_line(x+10, cy, x+length+13, cy, width=23, capstyle="round", fill=bg)
            c.create_oval(x+4, cy-2, x+8, cy+2, fill=color, outline="")
            c.create_text(x+13, cy, anchor="w", text=text, font=self.fonts["small"], fill=color)


class LibraryList(PartList):
    """Catalog-style rows keyed by registry IDs or native library paths."""

    keys = ("name", "category", "status")
    titles = ("Kütüphane", "Tür", "Durum")
    badges = {"Aktif": ("#11664b", "#c9efdc"), "Hazır": ("#385970", "#e7eef5"),
              "Arşivde": ("#83521e", "#fcebd5")}

    def __init__(self, parent, select, activate):
        super().__init__(parent, select, activate, self.sort_rows)
        self.order = (None, False)
        self.linked = set()
        self.link_action = None
        self.rows = {}
        self.canvas.configure(cursor="hand2")

    def destroy(self):
        self.select = self.edit = self.sort = None
        super().destroy()

    def positions(self):
        width = self.canvas.winfo_width()
        pos = {"name": 16}
        if width >= 450:
            pos["category"] = int(width * .56)
        pos["status"] = max(130, width - 125)
        return pos

    def badge_colors(self, status):
        return self.badges[status]

    def name_offset(self, row, y):
        c = self.canvas
        x, cy = 33, y + self.height // 2
        kind = row[2]
        color, bg = {"Katalog": ("#087e74", "#d8f1eb"), "Şematik": ("#4965aa", "#e6ecfc"),
                     "Footprint": ("#815399", "#f1e7f8")}[kind]
        c.create_oval(x-18, cy-18, x+18, cy+18, fill=bg, outline="")
        def line(*points):
            c.create_line(*(v + (x if i % 2 == 0 else cy) for i, v in enumerate(points)),
                          fill=color, width=2, capstyle="round", joinstyle="round")
        if kind == "Katalog":
            line(-9,-4, 0,-9, 9,-4, 0,1, -9,-4)
            for dy in (0, 5):
                line(-9,dy, 0,dy+5, 9,dy)
        elif kind == "Şematik":
            line(-11,0, -6,0, -6,-4, 6,-4, 6,4, -6,4, -6,0)
            line(6,0, 11,0)
        else:
            c.create_rectangle(x-5, cy-7, x+5, cy+7, outline=color, width=2)
            for dy in (-5, 0, 5):
                line(-10,dy, -8,dy)
                line(8,dy, 10,dy)
        color = "#139653" if row[0] in self.linked else "#d33636"
        c.create_oval(59, cy-7, 73, cy+7, fill=color, outline="", tags="global_link")
        return 83

    def on_dot(self, event):
        y = self.canvas.canvasy(event.y)
        return 55 <= getattr(event, "x", -1) <= 77 and abs(y % self.height - self.height // 2) <= 11

    def click(self, event):
        dot = self.on_dot(event)
        index = int(self.canvas.canvasy(event.y) // self.height)
        super().click(event)
        if dot and 0 <= index < len(self.items) and self.link_action:
            self.link_action(self.selection()[0])

    def double_click(self, event):
        if not self.on_dot(event):
            super().double_click(event)

    def sort_rows(self, key):
        self.order = (key, self.order[0] == key and not self.order[1])
        self.populate(self.rows, next(iter(self.selection()), None))

    def populate(self, rows, selected):
        self.rows = rows
        items = [(key, *values) for key, values in rows.items()]
        key, reverse = self.order
        if key:
            column = self.keys.index(key) + 1
            items.sort(key=lambda row: row[column].casefold(), reverse=reverse)
        self.set_rows(items, selected, self.order)

    def selection(self):
        return (self.items[self.index][0],) if self.index >= 0 else ()

    def selection_set(self, key):
        self.choose(next((i for i, row in enumerate(self.items) if row[0] == key), -1))

    def item(self, key, option):
        if option != "values":
            raise ValueError(option)
        return self.rows[key][:3]


class CatalogList(PartList):
    def __init__(self, parent, select, edit, sort, menu, star):
        self.selected = set()
        self.stars = set()
        self.anchor = 0
        self.menu = menu
        self.star = star
        super().__init__(parent, select, edit, sort)
        self.canvas.bind("<Button-3>", self.context)
        self.canvas.bind("<Control-a>", self.select_all)
        self.canvas.bind("<Escape>", lambda _: self.choose(self.index))
        for key, step in (("Up", -1), ("Down", 1)):
            self.canvas.bind("<Shift-" + key + ">", lambda _, n=step: self.choose(self.index+n, extend=True))

    def set_rows(self, items, selected, order):
        self.selected.intersection_update(row[0] for row in items)
        super().set_rows(items, selected, order)
        if self.selected and selected not in self.selected:
            self.index = next(i for i, row in enumerate(items) if row[0] in self.selected)
        if items and not self.selected:
            self.selected.add(items[self.index][0])
        self.anchor = self.index
        self.draw_rows()

    def is_selected(self, index):
        return self.items[index][0] in self.selected

    def name_offset(self, row, y):
        starred = row[0] in self.stars
        self.canvas.create_text(19, y+self.height/2, text="★" if starred else "☆",
                                font=("Segoe UI Symbol", 14), fill="#b67505" if starred else "#738995")
        return 36

    def choose(self, index, toggle=False, extend=False):
        if not 0 <= index < len(self.items):
            return
        key = self.items[index][0]
        if extend:
            start, end = sorted((index, self.anchor))
            self.selected = {row[0] for row in self.items[start:end+1]}
        else:
            self.anchor = index
            if toggle:
                self.selected.symmetric_difference_update({key})
            else:
                self.selected = {key}
        if self.selected and key not in self.selected:
            index = next(i for i, row in enumerate(self.items) if row[0] in self.selected)
        self.index = index
        self.reveal()
        self.draw_rows()
        self.select(self.items[index][0] if self.selected else None)
        return "break"

    def select_all(self, event=None):
        self.selected = {row[0] for row in self.items}
        self.draw_rows()
        if self.items:
            self.select(self.items[self.index][0])
        return "break"

    def click(self, event):
        self.canvas.focus_set()
        i = int(self.canvas.canvasy(event.y) // self.height)
        if event.x < 33 and 0 <= i < len(self.items):
            self.star(self.items[i][0])
            return "break"
        return self.choose(i, toggle=event.state & 4, extend=event.state & 1)

    def double_click(self, event):
        if event.x >= 33 and not event.state & 5:
            super().double_click(event)
        return "break"

    def context(self, event):
        i = int(self.canvas.canvasy(event.y) // self.height)
        if 0 <= i < len(self.items):
            self.canvas.focus_set()
            if not self.is_selected(i):
                self.choose(i)
            self.menu(event)
        return "break"
