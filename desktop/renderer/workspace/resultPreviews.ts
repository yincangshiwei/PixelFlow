import {computed,ref,shallowRef,watch} from 'vue'
import {lastBatch,running,summary} from '../jobs/run'
import {confirmAction,load,persist} from '../shared/browser'
import {stage} from './editor'
import {t} from '../i18n'

// 成片整理只保存当前轮次隐藏的序号。原批次仍用于计数、日志回放和续跑。
const hidden=shallowRef<ReadonlySet<number>>(new Set())
export const refreshVersion=ref(0)
const storageKey=()=>`hiddenPreviews.${lastBatch.value?.feature}`
watch(()=>lastBatch.value?.job_id,job=>{
 const saved=job&&load<{job:string,orders:number[]}|null>(storageKey(),null)
 hidden.value=new Set(saved&&saved.job===job&&Array.isArray(saved.orders)?saved.orders:[])
},{immediate:true,flush:'sync'})

const rows=computed(()=>lastBatch.value?.rows??[])
export const resultIndex=computed(()=>new Map(rows.value.map(row=>[row.item.id,row])))
export const resultRows=computed(()=>hidden.value.size?rows.value.filter(row=>!hidden.value.has(row.order)):rows.value)
export const hiddenCount=computed(()=>rows.value.length-resultRows.value.length)
export const previewCount=computed(()=>hiddenCount.value?resultRows.value.filter(row=>!!row.result).length:summary.value.ok)
export const confirmingPreview=ref(false)
function save(orders:Set<number>){
 hidden.value=orders
 persist(storageKey(),{job:lastBatch.value?.job_id,orders:[...orders]})
}
export function restorePreviews(){
 if(running.value||confirmingPreview.value||stage.value!=='results')return
 save(new Set())
 refreshVersion.value++
}
export async function hidePreviews(orders:number[],title:string){
 const job=lastBatch.value?.job_id
 if(!job||!orders.length||confirmingPreview.value||running.value||stage.value!=='results')return
 confirmingPreview.value=true
 try{
   if(!await confirmAction(t(title),t('从效果预览移出 {0} 项？保留原始素材、磁盘文件和批次记录。',[orders.length])))return
   if(job!==lastBatch.value?.job_id||running.value||stage.value!=='results')return
   save(new Set([...hidden.value,...orders]))
 }finally{confirmingPreview.value=false}
}
