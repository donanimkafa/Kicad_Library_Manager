"""Widget behavior for free-form properties, independent of any library."""

import tkinter as tk
from tkinter import ttk
from unittest import TestCase, mock

from kicad_manager.property_editor import PropertyEditor


class PropertyEditorTests(TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.root.update_idletasks)
        self.root.attributes("-alpha", 0)
        self.root.geometry("350x120")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10))
        style.configure("TEntry", padding=(6, 3))
        self.editor = PropertyEditor(self.root)
        self.editor.pack(fill="both", expand=True)
        self.root.update_idletasks()

    def test_inline_add_edit_remove_and_reset(self):
        editor = self.editor
        self.assertEqual(editor.rows(), ())
        with mock.patch.object(ttk.Entry, "focus_set", autospec=True) as focus:
            editor.set_rows([("Paket", "0805")])
            focus.assert_not_called()
            editor.add_button.invoke()
            focus.assert_called_once_with(editor._rows[-1][0])
        name, value = editor._rows[-1]
        name.insert(0, "Tolerans")
        value.insert(0, "±1 %")
        self.assertEqual(editor.rows(), (("Paket", "0805"), ("Tolerans", "±1 %")))
        line = editor._rows[0][0].master
        line.grid_slaves(row=0, column=2)[0].invoke()
        self.assertEqual(editor.rows(), (("Tolerans", "±1 %"),))
        editor.set_rows(())
        self.assertEqual(editor.rows(), ())
        self.assertFalse(editor.body.winfo_children())
        editor.add_row("Güç", "0,125 W")
        self.assertEqual(editor.rows(), (("Güç", "0,125 W"),))

    def test_preserves_partial_and_duplicate_rows_until_save(self):
        values = [("", "a"), ("Adi", ""), ("Adi", 'a "b"'), ("", "")]
        self.editor.set_rows(iter(values))
        self.assertEqual(self.editor.rows(), tuple(values))

    def test_small_panel_scroll_and_keyboard_navigation(self):
        editor = self.editor
        editor.set_rows((str(i), str(i * 10)) for i in range(25))
        self.root.update_idletasks()
        first = editor._rows[0][0].master
        self.assertLessEqual(first.winfo_width(), 350)
        self.assertGreaterEqual(editor.canvas.winfo_height(), first.winfo_height())
        for child in first.winfo_children():
            self.assertGreater(child.winfo_width(), 20)
            self.assertLessEqual(child.winfo_x() + child.winfo_width(), first.winfo_width())
        self.assertLess(editor.canvas.yview()[1], 1)
        editor.add_row()
        self.assertAlmostEqual(editor.canvas.yview()[1], 1, places=2)
        editor._rows[0][0].event_generate("<FocusIn>")
        self.assertAlmostEqual(editor.canvas.yview()[0], 0, places=2)
        editor._rows[0][1].event_generate("<MouseWheel>", delta=-120)
        self.assertGreater(editor.canvas.yview()[0], 0)
        editor.set_rows([("Paket", "0603")])
        self.root.update_idletasks()
        self.assertEqual(editor.canvas.yview(), (0, 1))
