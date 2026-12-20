import {computed,reactive,shallowRef} from 'vue'
import {defaults as inspection} from './inspection'
import {defaults as organize} from './organize'
import {defaults as dedupe} from './dedupe'
import type {Requests} from '../../../contracts/requests.mts'
import {filePage} from '../workspace/navigation'
import type {FileOutput} from '../domain/plan'

export type FileTool=Requests['files.analyze']['tool']
export const fileDefaults=()=>({
  check:inspection('check'),info:inspection('info'),dedupe:dedupe('dedupe'),
  rename:organize('rename'),archive:organize('archive')
})
export const drafts=reactive(fileDefaults())
export function fileParameters(tool:FileTool){
  const {in_place,...params}=drafts[tool]
  return params
}
export const fileOutput=computed<FileOutput|undefined>(()=>{
  const id=filePage.value?.id
  if(id==='info'||id==='archive'||id==='rename'&&!drafts.rename.in_place)return id
})
export const undo=shallowRef<{id:string,entries:string[]}>()
