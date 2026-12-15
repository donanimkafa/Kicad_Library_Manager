import React from 'react'
import type {Part} from './catalog'

export function Model({part:p,angle=-33,zoom=1}:{part:Part;angle?:number;zoom?:number}){
  const id=React.useId()
  const fill=(s:string)=>'url(#'+id+s+')'
  const passive=['Direnç','Kondansatör'].includes(p.category)
  const socket=p.category==='Konnektör'
  const metal=p.maker==='Bosch'
  const sides=p.pkg.startsWith('LQFP')?4:p.pkg==='SOIC-8'?2:0
  const count=sides===4?Number(p.pkg.split('-')[1])/4:4
  const n=Number.isInteger(count)&&count<=40&&count>0?count:10
  const label=p.name.length>11?[p.name.slice(0,9),p.name.slice(9)]:[p.name]
  return <svg viewBox="-240 -150 480 300" aria-label={p.name+' temsili model'} role="img">
    <defs>
      {Object.entries({pin:['#667280','#edf5fe','#8694a5','#38414c','#f5f8fe','#8596a9'],top:metal?['#fff','#b9c8d2','#72859a']:['#464951','#27292e','#16181c'],edge:['#17191e','#08090d','#2e3239'],ivory:['#fff','#dfd8c8','#b9ae98']}).map(([key,colors])=>
        <linearGradient key={key} id={id+key} x2={key==='pin'?0:1} y2="1">{colors.map((c,i)=><stop key={i} offset={i/(colors.length-1)} stopColor={c}/>)}</linearGradient>)}
    </defs>
    <g transform={'scale('+zoom+')'}>
      <ellipse cy="36" rx="154" ry="87" opacity=".72" style={{filter:'blur(17px)'}}/>
      {[20,15,10,5,0].map(z=><g key={z} transform={'translate(0 '+z+') scale(1 .68) rotate('+angle+')'}>
        {sides>0 && Array.from({length:sides},(_,i)=><g key={i} transform={'rotate('+i*360/sides+')'}>
          {Array.from({length:n},(_,j)=><rect key={j} x={-95+(j+.2)*190/n} y={-149+z} width={108/n} height={40} rx="1" fill={z===0?fill('pin'):'#586577'} stroke="#1c2433" strokeWidth=".7"/>)}
        </g>)}
        {passive||socket?<g>
          <rect x="-142" y="-70" width="284" height="140" rx="7" fill={socket?fill('ivory'):p.category==='Direnç'?'#24252a':'#bb8a57'}/>
          {socket?<><rect x="-120" y="-48" width="240" height="96" rx="5" fill="#67645e"/>{[-90,-30,30,90].map(x=><rect key={x} x={x} y="-36" width="12" height="65" fill="#efbd65"/>)}</>:<>{[-145,100].map(x=><rect key={x} x={x} y="-72" width="45" height="144" fill={fill('pin')} rx="5"/>)}<text textAnchor="middle" y="13" fontSize="34" fill="white">{p.name}</text></>}
        </g>:<g>
          <rect x="-114" y="-114" width="228" height="228" rx="9" fill={fill(z?'edge':'top')} stroke={z?'#151820':'#717983'} strokeWidth="1.5"/>
          {!z&&<g fill={metal?'#374353':'#c4c5c8'} textAnchor="middle">
            <circle cx="-92" cy="92" r="7" fill="#101114" stroke="#686969"/>
            <text y="-42" fontWeight="900" fontStyle="italic" fontSize="39" letterSpacing="-2">{p.maker==='STMicroelectronics'?'ST':p.maker.slice(0,3).toUpperCase()}</text>
            {label.map((s,i)=><text key={i} y={-4+i*25} fontFamily="monospace" fontSize="21">{s.slice(0,14)}</text>)}
            <text y="64" fontSize="13" letterSpacing="3">{p.pkg.slice(0,14)}</text>
          </g>}
        </g>}
      </g>)}
    </g>
  </svg>
}

export function Drawing({part,tab}:{part:Part;tab:string}){
  const foot=tab==='Footprint'
  const passive=['Direnç','Kondansatör'].includes(part.category)
  const sides=passive?2:part.pkg.startsWith('LQFP')?4:2
  const count=passive?1:Math.min(30,Math.max(1,Math.round((Number(part.pkg.split('-')[1])||4)/sides)))
  return <svg viewBox="-210 -145 420 290" aria-label={tab+' taslağı'}>
    <rect x="-88" y="-88" width="176" height="176" fill="#111b25" stroke={foot?'#d285e4':'#4ddedc'} strokeDasharray={foot?'5 3':''}/>
    {Array.from({length:sides},(_,i)=><g key={i} transform={'rotate('+i*360/sides+')'}>
      {Array.from({length:count},(_,j)=><rect key={j} x={foot?79:88} y={-82+(j+.2)*164/count} width={foot?27:38} height={foot?98/count:2} fill={foot?'#f6bc52':'#89e4ec'}/>)}
    </g>)}
    <circle cx="-71" cy="-71" r="4" fill="#eee"/>
    <text textAnchor="middle" y="5" fontSize="14" fill="white">{(foot?part.pkg:part.name).slice(0,18)}</text>
  </svg>
}
