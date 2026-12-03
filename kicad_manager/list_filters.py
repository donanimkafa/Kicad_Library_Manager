"""Exact-value selectors for the project list."""

from collections import Counter
from tkinter import ttk


class RowFilter:
    def __init__(self, parent, label, all_label, empty_label, width, on_change, *, qualified=False):
        self.all_label = all_label
        self.empty_label = empty_label
        self.qualified = qualified
        self.key = None
        self.keys = [None]
        self.labels = [all_label]
        ttk.Label(parent, text=label).pack(side="left", padx=(0, 5))
        self.box = ttk.Combobox(parent, state="readonly", width=width, values=self.labels)
        self.box.pack(side="left", padx=(0, 12), pady=3)
        self.box.current(0)

        def changed(_event):
            index = self.box.current()
            if index >= 0:
                self.key = self.keys[index]
                on_change()

        self.box.bind("<<ComboboxSelected>>", changed)

    def refresh(self, values):
        values = set(values)
        if self.key is not None:
            values.add(self.key)
        keys = sorted(values, key=lambda name: (self.short_name(name).casefold(), name.casefold(), name))
        labels = [self.short_name(key) if key else self.empty_label for key in keys]
        counts = Counter(labels)
        for index, (key, label) in enumerate(zip(keys, labels)):
            if key and (counts[label] > 1 or label == self.all_label):
                labels[index] = key if self.qualified and key != label else f"{key} (kayıt)"
        if [None, *keys] != self.keys or [self.all_label, *labels] != self.labels:
            self.keys = [None, *keys]
            self.labels = [self.all_label, *labels]
            self.box.configure(values=self.labels)
        self.box.current(self.keys.index(self.key))

    def short_name(self, key):
        return key.rsplit(":", 1)[-1] if self.qualified else key

    def select(self, key):
        self.key = key

    def accepts(self, value):
        return self.key is None or value == self.key
