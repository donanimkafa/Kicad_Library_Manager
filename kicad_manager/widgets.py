"""KiCad Manager — widgets."""

from tkinter import ttk
import math
import tkinter as tk

from .sexpr import ch, one, v, walk


def draw(c,x):
    c.delete('all'); w=c.winfo_width(); h=c.winfo_height()
    if not x or not x.node: return
    sym=x.kind=='Sembol'; shapes=[]; labels=[]; pts=[]
    def xy(n,k):
        a=one(n,k); return (float(a[1]),float(a[2])*(-1 if sym else 1))
    def line(points,color='#85d6cb',closed=False):
        if len(points)>1: shapes.append((points,color,closed)); pts.extend(points)
    rot=float((one(x.node,'at')+[0]*4)[3]) if not sym else 0
    for a in walk(x.node):
        try:
            k=a[0]
            if k in ('rectangle','fp_rect','fp_line'):
                i,j=xy(a,'start'); u,t=xy(a,'end')
                line([(i,j),(u,t)] if k=='fp_line' else [(i,j),(u,j),(u,t),(i,t),(i,j)])
            elif k in ('polyline','fp_poly'): line([tuple(float(z)*(-1 if sym and i else 1) for i,z in enumerate(b[1:3])) for b in ch(one(a,'pts'),'xy')])
            elif k in ('circle','fp_circle'):
                i,j=xy(a,'center'); r=float(v(a,'radius')) if sym else math.dist((i,j),xy(a,'end'))
                line([(i+r*math.cos(t*math.pi/24),j+r*math.sin(t*math.pi/24)) for t in range(49)])
            elif k=='pin' and sym and one(a,'at'):
                i,j=xy(a,'at'); ang=math.radians(float(one(a,'at')[3])); length=float(v(a,'length'))
                line([(i,j),(i+length*math.cos(ang),j-length*math.sin(ang))],'#ffbf69')
                labels.append((i,j,v(a,'number')))
            elif k=='pad' and not sym:
                i,j=xy(a,'at'); u,t=[float(b)/2 for b in one(a,'size')[1:3]]
                ang=math.radians(rot-float((one(a,'at')+[0]*4)[3])); co,si=math.cos(ang),math.sin(ang)
                path=[(-u,-t),(u,-t),(u,t),(-u,t)]
                if a[3] in ('circle','oval'): path=[(u*math.cos(b*math.pi/16),t*math.sin(b*math.pi/16)) for b in range(32)]
                line([(i+r*co-s*si,j+r*si+s*co) for r,s in path],'#b26442',True); labels.append((i,j,a[1]))
        except (ValueError,IndexError,TypeError): pass
    if not pts: c.create_text(w/2,h/2,text='Önizleme yok',fill='white'); return
    xs,ys=zip(*pts); cx=(min(xs)+max(xs))/2; cy=(min(ys)+max(ys))/2
    f=min((w-48)/max(max(xs)-min(xs),.2),(h-40)/max(max(ys)-min(ys),.2))
    def pt(i,j): return (w/2+(i-cx)*f,h/2+(j-cy)*f)
    for a,color,fill in shapes:
        coords=[pt(*z) for z in a]
        if fill: c.create_polygon(coords,fill=color)
        else: c.create_line(coords,fill=color,width=1.6)
    if len(labels)<90:
        for i,j,s in labels: c.create_text(*pt(i,j),text=s,fill='#fff7d5',font=('Segoe UI',8))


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


def gridview(parent,headers,widths,height=9):
    frame=ttk.Frame(parent);frame.pack(fill='both',expand=True)
    t=ttk.Treeview(frame,columns=list(range(len(headers))),show='headings',height=height,style='KPM.Treeview')
    for j,(name,width) in enumerate(zip(headers,widths)):
        t.heading(j,text=name);t.column(j,width=width,minwidth=55,stretch=True)
    sy=ttk.Scrollbar(frame,command=t.yview);sx=ttk.Scrollbar(frame,orient='horizontal',command=t.xview)
    t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
    sy.pack(side='right',fill='y');sx.pack(side='bottom',fill='x');t.pack(fill='both',expand=True)
    return t


def modeltext(a):
    if getattr(a,'model_override',None):return str(a.model_override)
    return ' | '.join(str(p or ('Eksik • '+old)) for old,p in a.models) or 'Model yok'
