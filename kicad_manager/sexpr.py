"""KiCad Manager — sexpr."""

import json
import re

from .common import need, q


class A(str): pass


class N(list): pass


tok=re.compile(r'\s+|;[^\r\n]*|"(?:[^"\\]|\\.)*"|[()]|[^\s()";]+')


def parse(s):
    stack=[N()]; pos=0
    for m in tok.finditer(s):
        if m.start()!=pos: raise ValueError('Geçersiz KiCad metni '+str(pos))
        pos=m.end(); t=m[0]
        if t.isspace() or t.startswith(';'): continue
        if t==')':
            need(len(stack)>1,'Fazladan parantez')
            stack.pop().end=pos; continue
        if t=='(': a=N()
        elif t.startswith('"'):
            try: a=A(json.loads(t))
            except ValueError: a=A(re.sub(r'\\(["\\])',r'\1',t[1:-1]))
        else: a=A(t)
        a.start=m.start(); a.end=pos; stack[-1].append(a)
        if t=='(': stack.append(a)
    need(pos==len(s) and len(stack)==1 and len(stack[0])==1 and isinstance(stack[0][0],N),'Eksik KiCad dosyası')
    return stack[0][0]


def ch(n,k=None): return [x for x in n if isinstance(x,N) and x and (k is None or x[0]==k)]


def one(n,k): return next(iter(ch(n,k)),[])


def v(n,k,d=''):
    x=one(n,k); return x[1] if len(x)>1 else d


def walk(n):
    for x in ch(n): yield x; yield from walk(x)


def prop(n,k): return next((x for x in ch(n,'property') if len(x)>2 and x[1].casefold()==k.casefold()),[])


def field(n,k):
    x=prop(n,k); return x[2] if x else ''


def ref(n): return field(n,'Reference') or next((x[2] for x in ch(n,'fp_text') if x[1]=='reference'),'?')


def edit(s,c,i=0,end=None):
    end=len(s) if end is None else end; out=[]
    for a,b,z in sorted(set(c)):
        need(i<=a<=b<=end,'Çakışan değişiklik. İşlem durdu.')
        out.extend([s[i:a],z]); i=b
    return ''.join(out)+s[i:end]


def sub(a,z): return (a.start,a.end,q(z))


def drop(a): return (a.start,a.end,'')


def raw(s,n,c=()): return edit(s,c,n.start,n.end)


def symtext(s,n,name,link=None,more=()):
    c=list(more)+[sub(n[1],link or name)]
    for u in ch(n,'symbol'):
        m=re.search(r'(_\d+_\d+)$',u[1])
        need(m,'Tanımsız sembol birimi '+u[1]); c.append(sub(u[1],name+m[1]))
    return raw(s,n,c)


def sexpr_children(source):
    """Return the direct child expressions of a KiCad S-expression."""
    depth = 0
    start = None
    for token in re.finditer(r'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+', source):
        value = token.group()
        if value == "(":
            if depth == 1:
                start = token.start()
            depth += 1
        elif value == ")":
            depth -= 1
            if depth == 1 and start is not None:
                yield source[start:token.end()]
                start = None
