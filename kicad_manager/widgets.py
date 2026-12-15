"""KiCad Manager — widgets."""

from tkinter import ttk
import tkinter as tk



def asset_warning(missing):
    labels = {"symbol": "sembol", "footprint": "footprint", "model_3d": "3B model"}
    return " Bulunamayan dosya: " + ", ".join(labels[key] for key in sorted(missing)) + "." if missing else ""


def noteview(parent,title,content):
    t=tk.Toplevel(parent);t.title(title);t.geometry('780x510')
    box=tk.Text(t,wrap='word',font=('Segoe UI',10),padx=15,pady=14);scroll=ttk.Scrollbar(t,command=box.yview);scroll.pack(side='right',fill='y');box.pack(fill='both',expand=True);box.configure(yscrollcommand=scroll.set);box.insert('1.0',content);box.config(state='disabled')


def button(parent,label,fn,style='TButton',side='left'):
    b=ttk.Button(parent,text=label,command=fn,style=style);b.pack(side=side,padx=3,pady=3);return b


def bar(parent):
    f=ttk.Frame(parent);f.pack(fill='x',pady=2);return f


def action_menu(parent, label, actions):
    control = ttk.Menubutton(parent, text=label)
    menu = tk.Menu(control, tearoff=False)
    for title, command in actions:
        menu.add_command(label=title, command=command)
    control.configure(menu=menu)
    return control
