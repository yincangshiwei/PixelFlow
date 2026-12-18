import {computed,ref} from 'vue'
import {full,type Drafts,type Feature,type Item,type Layer} from '../domain/catalog'
import {items,itemFromPath} from './materials'
import {inform,message} from '../shared/browser'

const local=ref<Item[]>([])
export const fonts=ref<string[]>([])
export const layerAssets=computed(()=>[...local.value,...items.value])
export const assetFor=(l:Layer)=>layerAssets.value.find(it=>it.id===l.asset||full(it)===l.asset)
export const layersFor=(f:Feature,d:Drafts)=>f==='image_overlay'?d.image_overlay.elements:f==='img2doc'?d.img2doc.overlay_layers:[]
export function layerIssue(layers:Layer[]){
 for(const l of layers){
  if(!l.visible||l.type!=='image')continue
  if(!l.asset||(!assetFor(l)&&!absolute(l.asset)))return '「'+(l.name||'未命名图片')+'」缺少可用图片，请重新选择来源或隐藏元素'
 }
 return ''
}
export function absolute(s:string){return /^(?:[a-z]:[\\/]|[\\/])/i.test(s)}
export function resources(f:Feature,d:Drafts){
 const list=new Set<string>()
 for(const l of layersFor(f,d))if(l.visible){
   if(l.type==='image'){
     const file=assetFor(l)
     list.add(file?full(file):l.asset)
   }else{
     if(absolute(l.fontFamily))list.add(l.fontFamily)
     if(l.source==='excel')list.add(l.excelFile)
   }
 }
 if(f==='img2doc'&&d.img2doc.sort_mode==='excel_sort')list.add(d.img2doc.excel_path)
 if(f==='metadata_edit'&&!d.metadata_edit.clear_all)
   for(const field of Object.values(d.metadata_edit.fields))if(field.enabled&&field.source==='excel')list.add(field.excel_file)
 return [...list].filter(absolute)
}
export async function selectFile(e:Event,apply:(path:string)=>void|Promise<void>){
 const picker=e.target as HTMLInputElement
 const file=picker.files?.[0]
 picker.value=''
 if(!file)return
 try{
   const path=window.pixelHost.filePath(file)
   if(!path)throw Error('请选择本机文件')
   if(await window.pixelHost.authorize([path],'assets'))await apply(path)
 }catch(error){inform(message(error))}
}
export async function loadLayerFile(e:Event,l:Layer){
 await selectFile(e,async path=>{
   const info=await window.pixelHost.engine['asset.info']({path})
   const it=itemFromPath(path,path,info.version)
   if(!local.value.some(x=>x.id===path))local.value.push({...it,w:info.width,h:info.height})
   l.asset=path;l.fileName=it.name
 })
}
