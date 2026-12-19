import {computed,nextTick,ref,shallowReactive} from 'vue'
import {popup} from '../shared/browser'
import {waitForPreviews} from '../../preview-wait.mts'

// 设置和切换模型共用一道入口。图块和主图可能同版，须等到最后一次请求真正结束。
const pending=shallowReactive(new Set<Promise<unknown>>())
export const previewPending=computed(()=>pending.size>0)
export const changingRuntime=ref(false)
export const background=ref(document.hidden)
export const previewPaused=computed(()=>changingRuntime.value||popup.value==='settings'||background.value)
export async function trackPreview<T>(job:Promise<T>){
 pending.add(job)
 try{return await job}finally{pending.delete(job)}
}
export async function drainPreviews(){
 await nextTick()
 await waitForPreviews(pending)
}
