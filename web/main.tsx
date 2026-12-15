import React,{useState,useRef,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Model,Drawing} from './Preview'
import {samples,keys,fields,normalize,validate,type Part} from './catalog'
import icons from './icons'

const storageKey='kicad-demo-v1'
const tabs=['3D Model','Sembol','Footprint']
const sections=['Parçalar','Tedarikçiler','Kütüphaneler']
function Icon({name,size=18}:{name:keyof typeof icons;size?:number}){
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>{icons[name].map(([tag,attrs],i)=>React.createElement(tag,{...attrs,key:i}))}</svg>
}
function Dialog({title,close,children}:{title:string;close:()=>void;children:React.ReactNode}){
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{ref.current?.showModal()},[])
  return <dialog ref={ref} onCancel={close} aria-label={title}><header><h2>{title}</h2><button aria-label="Kapat" onClick={close}><Icon name="X"/></button></header>{children}</dialog>
}
function Inspector({part:p,edit}:{part:Part;edit:()=>void}){
  const [tab,setTab]=useState(tabs[0]),[angle,rotate]=useState(-33),[zoom,scale]=useState(1)
  const [modal,show]=useState(''),[copy,setCopy]=useState('IPN kopyala')
  const missing=tab===tabs[0]&&p.status!=='Tam'
  const viewport=<div className="viewport">
    {missing?<p>Bu parça için 3D model eksik.</p>:tab===tabs[0]?<div className="orbit" onPointerDown={e=>e.currentTarget.setPointerCapture(e.pointerId)} onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))rotate(a=>a+e.movementX*.65)}}><Model part={p} angle={angle} zoom={zoom}/></div>:<Drawing part={p} tab={tab}/>}
    <span className="caption">Temsili görünüm</span>
    {!modal&&<button className="expand" title="Büyüt" onClick={()=>show(tab)}><Icon name="Expand"/></button>}
    {tab===tabs[0]&&!missing&&<div className="tools">
      <button title="Görünümü sıfırla" onClick={()=>{rotate(-33);scale(1)}}><Icon name="RotateCcw"/></button>
      <button title="Yakınlaştır" onClick={()=>scale(Math.min(2,zoom+.2))}><Icon name="ZoomIn"/></button>
      <button title="Uzaklaştır" onClick={()=>scale(Math.max(.5,zoom-.2))}><Icon name="ZoomOut"/></button>
    </div>}
  </div>
  const facts=<dl>{(['id','pkg','category','maker','status'] as const).map(k=><div key={k}><dt>{fields[k]}</dt><dd>{p[k]}</dd></div>)}</dl>
  return <aside className="panel">
    <header><div><h2>{p.name}</h2><span>{p.maker}</span></div><button title={copy} onClick={async()=>{try{await navigator.clipboard.writeText(p.id);setCopy('Kopyalandı')}catch{show('IPN')}setTimeout(()=>setCopy('IPN kopyala'),1600)}}><Icon name={copy==='Kopyalandı'?'Check':'Copy'}/></button></header>
    {viewport}
    <div className="tabs">{tabs.map(t=><button key={t} aria-pressed={tab===t} onClick={()=>setTab(t)}>{t}</button>)}</div>
    {facts}
    <footer><button onClick={()=>show('Parça bilgileri')}><Icon name="FileText"/>Bilgi kartı</button><button onClick={edit}><Icon name="Pencil"/>Düzenle</button></footer>
    {modal&&<Dialog title={modal+' · '+p.name} close={()=>show('')}>{tabs.includes(modal)?<div className="large">{viewport}</div>:modal==='IPN'?<input readOnly value={p.id} onFocus={e=>e.target.select()}/>:<>{facts}<button onClick={()=>window.print()}>Yazdır / PDF</button></>}</Dialog>}
  </aside>
}
function load(){
  try{const rows=validate(JSON.parse(localStorage.getItem(storageKey)||'[]'));if(rows.length)return rows}catch{}
  return samples
}
function App(){
  const [parts,setParts]=useState(load),[id,select]=useState(parts[0].id)
  const [q,search]=useState(''),[filters,filter]=useState<Record<string,string>>({})
  const [page,go]=useState(0),[grid,layout]=useState(false),[modal,show]=useState(''),[error,warn]=useState('')
  const [saved,persist]=useState(true)
  const input=useRef<HTMLInputElement>(null)
  useEffect(()=>{
    const key=(e:KeyboardEvent)=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();input.current?.focus()}}
    window.addEventListener('keydown',key)
    return ()=>window.removeEventListener('keydown',key)
  },[])
  const matches=parts.filter(p=>keys.every(k=>!filters[k]||p[k]===filters[k])&&normalize(keys.map(k=>p[k]).join(' ')).includes(normalize(q)))
  const rows=matches.slice(page*8,page*8+8)
  const current=rows.find(p=>p.id===id)||rows[0]
  function reset(){search('');filter({});go(0)}
  function open(name:string){warn('');show(name)}
  function commit(next:Part[]){
    validate(next)
    try{localStorage.setItem(storageKey,JSON.stringify(next));persist(true)}catch{persist(false)}
    setParts(next);reset();select(next[0].id);open('')
  }
  function submit(e:React.FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    try{
      if(modal==='İçe aktar'){
        const list=JSON.parse(String(data.get('json')))
        if(!Array.isArray(list)||!list.length)throw Error('Bir JSON parça listesi girin.')
        commit([...list,...parts])
      }else{
        const item=Object.fromEntries(keys.map(k=>[k,String(data.get(k)).trim()])) as Part
        commit([item,...parts.filter(p=>modal!=='Parçayı düzenle'||p.id!==current.id)])
      }
    }catch(err){warn(err instanceof SyntaxError?'JSON biçimini kontrol edin.':String(err).replace('Error: ',''))}
  }
  return <>
    <div className="top"><div className="wrap">
      <strong><Icon name="CircuitBoard" size={33}/>KiCad Manager</strong>
      <nav>{sections.map((s,i)=><button key={s} disabled={i!==0} title={i?'Prototip kapsamı dışında':'Katalog'} onClick={reset}>{s}</button>)}</nav>
      <small><Icon name="Layers"/> {saved?'Yerel demo':'Geçici oturum'}</small><b className="avatar">AM</b>
    </div></div>
    <main className="wrap">
      <div className="path">Dronmarket <span>/</span> Ar-Ge Kütüphanesi</div>
      <header className="heading"><h1>Parça kataloğu <small>{matches.length}</small></h1>
        <button onClick={()=>open('İçe aktar')}><Icon name="Import"/>İçe aktar</button>
        <button className="primary" onClick={()=>open('Parça ekle')}><Icon name="Plus"/>Parça ekle</button>
      </header>
      <section className="panel bar">
        <label><Icon name="Search" size={21}/><input type="search" ref={input} value={q} onChange={e=>{search(e.target.value);go(0)}} placeholder="MPN, IPN veya değer ara" aria-label="Parça ara"/><kbd>Ctrl K</kbd></label>
        {(['category','maker','status'] as const).map(k=><select key={k} aria-label={fields[k]} value={filters[k]||''} onChange={e=>{filter({...filters,[k]:e.target.value});go(0)}}>
          <option value="">{fields[k]}</option>{Array.from(new Set(parts.map(p=>p[k]))).sort().map(v=><option key={v}>{v}</option>)}
        </select>)}
        <div className="switch">{[false,true].map(g=><button key={String(g)} title={g?'Kart görünümü':'Liste görünümü'} aria-pressed={grid===g} onClick={()=>layout(g)}><Icon name={g?'LayoutGrid':'List'} size={21}/></button>)}</div>
      </section>
      <div className="content">
        <section className="panel results">
          {!grid&&<div className="row labels"><span>Parça</span><span>Kategori</span><span>Kılıf</span><span>Durum</span></div>}
          <div className={grid?'cards':''}>{rows.map(p=><button key={p.id} className="row" aria-pressed={p===current} onClick={()=>{select(p.id);if(window.innerWidth<=920)requestAnimationFrame(()=>document.querySelector("aside")?.scrollIntoView({block:"start"}))}}>
            <span className="part"><i><Model part={p}/></i><span><b>{p.name}</b><code>{p.id}</code></span></span>
            <span>{p.category}</span><span>{p.pkg}</span>
            <span className={p.status==='Tam'?'good':'bad'}><Icon name={p.status==='Tam'?'CircleCheck':'TriangleAlert'}/>{p.status}</span>
          </button>)}</div>
          {!current&&<div className="empty"><h2>Parça bulunamadı</h2><button onClick={reset}>Arama ve filtreleri temizle</button></div>}
          {!!current&&<footer><span>{page*8+1}–{page*8+rows.length} / {matches.length} parça</span>
            <button disabled={!page} title="Önceki sayfa" onClick={()=>go(page-1)}><Icon name="ChevronLeft"/></button>
            <b>{page+1}</b><span>/ {Math.ceil(matches.length/8)}</span>
            <button title="Sonraki sayfa" disabled={(page+1)*8>=matches.length} onClick={()=>go(page+1)}><Icon name="ChevronRight"/></button>
          </footer>}
        </section>
        {current&&<Inspector key={current.id} part={current} edit={()=>open('Parçayı düzenle')}/>}
      </div>
      <p className="note">Örnek katalog · {saved?'Değişiklikler bu tarayıcıda saklanır.':'Tarayıcı depolaması kapalı. Değişiklikler yalnızca bu oturumda kalır.'}</p>
    </main>
    {modal&&<Dialog title={modal} close={()=>open('')}><form onSubmit={submit}>
      {modal==='İçe aktar'?<><p>JSON listesini yapıştırın. Aynı IPN ile ikinci kayıt oluşturulmaz.</p><textarea name="json" required defaultValue={JSON.stringify([{...samples[5],id:'RES-0099',name:'1 kΩ'}],null,2)}/></>:keys.map(k=><label key={k}>{fields[k]}
        {k==='status'?<select name={k} defaultValue={modal==='Parçayı düzenle'?current.status:'3D eksik'}><option>Tam</option><option>3D eksik</option></select>:<input name={k} maxLength={64} required defaultValue={modal==='Parçayı düzenle'?current[k]:''}/>}</label>)}
      {error&&<p role="alert">{error}</p>}<button className="primary">Kaydet</button>
    </form></Dialog>}
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)

