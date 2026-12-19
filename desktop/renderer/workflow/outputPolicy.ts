import {computed,reactive,ref} from 'vue'
import {nodeLabel,outputOptions,type FlowNode,type OutputOptions} from '../domain/workflow'
import {outputRoute,publicDirectory} from '../domain/workflowDestination'
import type {Policy} from '../domain/plan'
import {policy as local} from '../workspace/editor'
import {graph} from './document'
import {preview} from './execution'
import {t} from '../i18n'

export const outputFolded=ref(false)
export function locked(node:FlowNode){
 // Only saved → images can switch directly to a result wire.
 return graph.value.edges.some(e=>e.input==='path'&&(e.to===node.id||e.from===node.id&&e.port==='saved'))
}
export function enabled(node:FlowNode){return node.kind==='output'||node.output.enabled}
export function overwrite(node:FlowNode){
 if(!enabled(node))return false
 const {options,original,replacing}=outputRoute(graph.value,node)
 return replacing||(original?options.mode==='overwrite':options.replace)
}
export function useOutputPolicy(node:()=>FlowNode){
 const output=computed(()=>node().output)
 const route=computed(()=>outputRoute(graph.value,node()))
 const label=computed(()=>nodeLabel(graph.value,node()))
 function change(patch:Partial<OutputOptions>){
  output.value.options={...outputOptions(output.value),...patch}
 }
 function flag(key:'sub'|'keep'|'replace'|'matting'){
  return computed({get:()=>route.value.options[key],set:(value:boolean)=>change({[key]:value})})
 }
 const policy:Policy=reactive({
  mode:computed({
   get:()=>route.value.options.mode,
   set:(mode:Policy['mode'])=>change(route.value.options.routing?{mode,routing:'local'}:{mode})
  }),
  sub:flag('sub'),keep:flag('keep'),replace:flag('replace'),matting:flag('matting'),
  desktop:computed(()=>local.desktop),selected:false,
  custom:computed({get:()=>output.value.path,set:(v:string)=>output.value.path=v})
 })
 // Keep showing the parent directory while an unfinished node prevents a full preview.
 function directory(n:FlowNode):string{
  const step=preview.value.steps.find(s=>s.id===n.id)
  if(step)return step.directory
  if(n.kind==='path')return n.params.path.trim()
  const r=outputRoute(graph.value,n)
  if(r.original||r.replacing&&r.replaceIssue)return ''
  const from=r.linked??(r.inherit?r.parent:undefined)
  return publicDirectory(n,r,local.desktop,from?directory(from):undefined).directory
 }
 const linked=computed(()=>{
  const from=route.value.linked
  if(from)return directory(from)||(from.kind==='path'?from.params.path:t('{0} · 保存目录',[nodeLabel(graph.value,from,t)]))
 })
 const upstream=computed(()=>{
  const {parent,replacing}=route.value
  if(parent)return directory(parent)||t('{0} · 等待规划',[nodeLabel(graph.value,parent,t)])
  if(replacing)return t('上游未保存，请重新选择路径')
 })
 const destination=computed(()=>directory(node()))
 return {policy,route,label,linked,upstream,destination,change}
}
