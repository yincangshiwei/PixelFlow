import {computed} from 'vue'
import {t} from '../i18n'
import {drafts,feature} from '../workspace/editor'
import {focused as current,results} from '../workspace/gallery'
import {lastBatch} from '../jobs/run'
import {layersFor} from '../workspace/layerAssets'
import {workingImage} from '../workspace/single'
import {type Item,dim,metaNames,stem,type MetaKey} from '../domain/catalog'
import {geometry,upscale} from '../domain/layout'

const options=computed(()=>results.value&&lastBatch.value?lastBatch.value.options:drafts)
export const layout=computed(()=>options.value.transparent_image)
export const page=computed(()=>options.value.img2doc)
export const layers=computed(()=>layersFor(feature.value,options.value))

export function frame(item:Item,original=false){
 const source=original?item:workingImage(item)
 const w=source.w||1,h=source.h||1
 if(!original&&feature.value==='img2doc')return {w:page.value.width_cm,h:page.value.height_cm,x:0,y:0,px:100,py:100,color:'#fff'}
 const process=!original&&feature.value==='transparent_image'
 const rect=process?geometry(layout.value,w,h):{w,h,x:0,y:0,px:100,py:100}
 return {...rect,color:process&&layout.value.enable_layout?layout.value.canvas_color:'transparent'}
}
export const sizeLabel=computed(()=>{
 if(!current.value)return ''
 const it=workingImage(current.value)
 if(feature.value==='img2doc')return page.value.width_cm+' × '+page.value.height_cm+' cm'
 if(!results.value&&feature.value==='upscale'&&options.value.upscale.engine==='imagesr'&&it.w){
  const {w,h,overLimit}=upscale(it,options.value.upscale)
  const size=dim(w,h)+' px'
  return overLimit?t('超出上限 {0}',[size]):size
 }
 if(it.resultSize)return dim(it.resultSize[0],it.resultSize[1])+' px'
 if(!it.w)return t('尺寸未知')
 if(feature.value==='upscale'){
  const {w,h}=upscale(it,options.value.upscale)
  return t('上限 {0}',[dim(w,h)+' px'])
 }
 if(feature.value==='transparent_image'&&layout.value.enable_trim&&!layout.value.enable_layout)return t('按裁边结果')
 const r=frame(it)
 return dim(r.w,r.h)+' px'
})
export const metadataSummary=computed(()=>{
 const p=options.value.metadata_edit,it=current.value
 if(p.clear_all)return t('将清空全部元数据')
 return (Object.keys(metaNames) as MetaKey[]).filter(k=>p.fields[k].enabled).map(k=>{
  const f=p.fields[k]
  const value=f.source==='filename'&&it?stem(it):f.source==='excel'?t('Excel 第 {0} 列',[f.data_column]):f.value||t('空')
  return t(metaNames[k])+' · '+value
 }).join('　')||t('未选择写入字段')
})
