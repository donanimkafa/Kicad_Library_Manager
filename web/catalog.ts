export type Part = {id:string; name:string; maker:string; category:string; pkg:string; status:string}
export const samples: Part[] = [
  ['CMP-0142','STM32H743VIT6','STMicroelectronics','MCU','LQFP-100'],
  ['CMP-0098','STM32F405RGT6','STMicroelectronics','MCU','LQFP-64'],
  ['SEN-0034','ICM-42688-P','TDK InvenSense','Sensör','LGA-14','3D eksik'],
  ['SEN-0021','BMP390','Bosch','Sensör','LGA-10'],
  ['PWR-0017','TPS54331','Texas Instruments','Güç','SOIC-8'],
  ['RES-0005','10 kΩ','Yageo','Direnç','0603'],
  ['CAP-0012','100 nF','Murata','Kondansatör','0603'],
  ['CON-0048','JST-GH','JST','Konnektör','1.25 mm (GH)'],
  ['CMP-0151','STM32F103C8T6','STMicroelectronics','MCU','LQFP-48'],
  ['SEN-0040','BME280','Bosch','Sensör','LGA-8'],
  ['PWR-0019','LM358D','Texas Instruments','Op-Amp','SOIC-8'],
  ['RES-0006','4.7 kΩ','Yageo','Direnç','0402'],
  ['CAP-0020','10 µF','Murata','Kondansatör','0805','3D eksik'],
  ['RES-0015','330 Ω','Yageo','Direnç','0603'],
  ['CAP-0024','22 pF','Murata','Kondansatör','0402'],
  ['CMP-0160','STM32F407VGT6','STMicroelectronics','MCU','LQFP-100']
].map(([id,name,maker,category,pkg,status='Tam'])=>({id,name,maker,category,pkg,status}))

export const fields = {id:'IPN',name:'MPN / Değer',maker:'Üretici',category:'Kategori',pkg:'Kılıf',status:'Durum'}
export const keys = Object.keys(fields) as (keyof Part)[]
export const normalize = (s:string)=>s.toLowerCase().replaceAll('ı','i').normalize('NFD').replace(/\p{M}/gu,'').trim()
export function validate(items:Part[]){
  const ids = new Set<string>()
  for(const item of items){
    if(!item || keys.some(k=>typeof item[k]!=='string'||!item[k].trim()) || !['Tam','3D eksik'].includes(item.status))
      throw Error('Tüm alanları doldurun. Durum “Tam” veya “3D eksik” olmalı.')
    const id=normalize(item.id)
    if(ids.has(id)) throw Error('Aynı IPN iki kez kullanılamaz. '+item.id)
    ids.add(id)
  }
  return items
}
