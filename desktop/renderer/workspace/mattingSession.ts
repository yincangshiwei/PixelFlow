import {computed,ref,shallowRef} from 'vue'
import {t} from '../i18n'
import {changingRuntime} from '../preview/pending'
import type {ResidentModel} from '../../../contracts/responses.mts'

export const resident=shallowRef<ResidentModel|null>(null)
export const mattingFailure=ref('')
export const mattingPhase=ref<''|'loading'|'releasing'>('')
export const mattingBusy=computed(()=>changingRuntime.value||!!mattingPhase.value)

// 默认配置通过校验并不代表权重已经进入内存。
export function mattingBlocked(model:string):string{
 if(changingRuntime.value)return t('正在切换运行环境…')
 if(mattingPhase.value==='releasing')return t('正在释放模型…')
 if(mattingPhase.value==='loading')return t('正在加载抠图模型…')
 if(mattingFailure.value)return t('模型加载失败，请重试或更换模型')
 return resident.value?.model===model?'':t('请先加载抠图模型')
}
