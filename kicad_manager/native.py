"""KiCad Manager — native."""

from pathlib import Path
import json

from .common import need, put, read


def native(job):
    import pcbnew as pcb
    d=json.loads(read(job)); b=pcb.LoadBoard(d['board'])
    io=pcb.PCB_IO_MGR.FindPlugin(pcb.PCB_IO_MGR.KICAD_SEXP)
    dest=Path(d['dest']); lookup={f.m_Uuid.AsString().lower():f for f in b.GetFootprints()}
    for uid,name in d['items']:
        f=lookup.get(uid.lower()); need(f is not None,'PCB UUID bulunamadı '+uid)
        f.SetFPIDAsString('Recovered:'+name)
        f.SetReference('REF**'); f.SetValue(name)
        io.FootprintSave(str(dest),f)
        need((dest/(name+'.kicad_mod')).exists(),'Footprint yazılamadı '+name)
    put(job.with_suffix('.ok'),'OK')
