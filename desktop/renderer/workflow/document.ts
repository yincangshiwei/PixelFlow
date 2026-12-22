import {computed,ref} from 'vue'
import {clone} from '../domain/catalog'
import {type Flow,type FlowNode,type Kind,type Edge,parseFlow,createNode,connectionError,orderedNodes} from '../domain/workflow'
import {popup,download,inform,confirmAction} from '../shared/browser'
import {workflowOpen,workflowRunning} from './session'
import {runtime} from '../workspace/runtimeSettings'
import {t} from '../i18n'

const blank=():Flow=>({version:2,name:'未命名流程',nodes:[],edges:[]})
const initial=blank()
const firstNode=(f:Flow)=>f.nodes.find(n=>n.output.enabled)?.id??f.nodes[2]?.id??f.nodes[0]?.id??''
export const graph=ref<Flow>(clone(initial))
const snapshot=ref(JSON.stringify(initial))
export const dirty=computed(()=>JSON.stringify(graph.value)!==snapshot.value)
export const selectedId=ref(firstNode(initial))
export const selectedEdge=ref<Edge>()
export const currentNode=computed(()=>graph.value.nodes.find(n=>n.id===selectedId.value))
export const fitRequest=ref(0)
export const focusRequest=ref(0)
export const editingNode=ref<FlowNode>()
export const activeTemplate=ref('')
export const officialDescription=ref('')
export const undoStack=ref<Flow[]>([]),redoStack=ref<Flow[]>([])
export function select(id=''){
 selectedId.value=id
 selectedEdge.value=undefined
}
export function revealNode(id:string){
 select(id)
 focusRequest.value++
}
export function checkpoint(){
 if(workflowRunning.value)return
 undoStack.value.push(clone(graph.value))
 if(undoStack.value.length>40)undoStack.value.shift()
 redoStack.value=[]
}
export function historyStep(redo=false){
 if(workflowRunning.value)return
 const before=redo?redoStack:undoStack,after=redo?undoStack:redoStack
 const prior=before.value.pop()
 if(!prior)return
 after.value.push(graph.value)
 prior.name=graph.value.name
 graph.value=prior
 select(currentNode.value?.id||'')
}
let replacing=false
type LoadOptions={imported?:boolean,description?:string,beforeReplace?:()=>boolean|void}
export async function loadFlow(next:Flow,{imported=false,description='',beforeReplace}:LoadOptions={}){
 if(replacing||workflowRunning.value||!workflowOpen.value)return
 if(dirty.value){
  const previous=graph.value,content=JSON.stringify(previous),origin=popup.value
  replacing=true
  try{
   if(!await confirmAction(t('放弃改动'),t('当前流程尚未保存，放弃改动并打开另一份流程？')))return
  }finally{replacing=false}
  if(workflowRunning.value||!workflowOpen.value||popup.value!==origin||
    graph.value!==previous||JSON.stringify(previous)!==content)return
 }
 if(beforeReplace?.()===false)return
 graph.value=clone(next)
 snapshot.value=imported?'':JSON.stringify(next)
 select(firstNode(next))
 undoStack.value=[];redoStack.value=[]
 fitRequest.value++;popup.value=''
 activeTemplate.value=''
 officialDescription.value=description
 return true
}
export function fresh(){return loadFlow(blank())}
// 数值框暂时为空时，模型仍保留上一次合法值。提交或保存前先核对编辑中的文本。
export function validFields(){
 return document.querySelector<HTMLInputElement>('.flow-settings .rename-rules input:invalid')?.reportValidity()??true
}
export function openSave(){
 if(graph.value.nodes.length&&!workflowRunning.value&&validFields())popup.value='flow-save'
}
export function markSaved(name:string){
 activeTemplate.value=name
 officialDescription.value=''
 graph.value.name=name
 snapshot.value=JSON.stringify(graph.value)
}
export function renameTemplate(previous:string,next:string){
 if(activeTemplate.value!==previous)return
 activeTemplate.value=next
 if(!next){snapshot.value='';return}
 const changed=dirty.value
 graph.value.name=next
 if(!changed)snapshot.value=JSON.stringify(graph.value)
}
export function exportFlow(){
 if(!validFields())return
 try{
  const data=JSON.stringify(parseFlow(graph.value,t),null,2)
  download(graph.value.name.replace(/[\\/:*?"<>|]/g,'_')+'.pixelflow.json',data)
 }catch(e){inform((e as Error).message)}
}
export async function importFlow(file:File){
 try{
  if(file.size>8*1024*1024)throw Error(t('流程文件不能超过 8 MB'))
  const previous=graph.value
  const text=await file.text()
  if(graph.value!==previous||popup.value)return
  await loadFlow(parseFlow(JSON.parse(text.replace(/^\uFEFF/,'')),t),{imported:true})
 }catch(e){inform(t('无法导入流程 · {0}',[(e as Error).message]))}
}
export function add(kind:Kind,x:number,y:number,source?:FlowNode){
 if(workflowRunning.value)return
 if(graph.value.nodes.length>=128)return inform('当前版本最多支持 128 个节点')
 const node=createNode(kind,Math.round(x),Math.round(y))
 if(source){node.params=clone(source.params);node.preset=source.preset;node.output=clone(source.output)}
 else if(kind==='transparent_image')node.params.matting_model=runtime.model
 checkpoint()
 graph.value.nodes.push(node);select(node.id)
}
export function connect(edge:Edge){
 if(workflowRunning.value)return
 const error=connectionError(graph.value,edge,t)
 if(error)return inform(error)
 checkpoint()
 graph.value.edges.push(edge)
 select(edge.to)
}
export function disconnect(edge:Edge){
 if(workflowRunning.value)return
 checkpoint()
 graph.value.edges=graph.value.edges.filter(e=>e.to!==edge.to||e.input!==edge.input)
 selectedEdge.value=undefined
}
export function removeSelection(){
 if(workflowRunning.value)return
 if(selectedEdge.value)return disconnect(selectedEdge.value)
 const id=selectedId.value
 if(!id)return
 checkpoint()
 graph.value.nodes=graph.value.nodes.filter(n=>n.id!==id)
 graph.value.edges=graph.value.edges.filter(e=>e.from!==id&&e.to!==id)
 select()
}
export function arrange(){
 if(workflowRunning.value||!graph.value.nodes.length)return
 checkpoint()
 const depths=new Map<string,number>(),rows=new Map<number,number>()
 const {edges}=graph.value
 for(const n of orderedNodes(graph.value)){
  const level=Math.max(0,...edges.filter(e=>e.to===n.id).map(e=>(depths.get(e.from)??0)+1))
  depths.set(n.id,level)
 }
 // Place directory inputs immediately to the left of their consumers.
 for(const n of graph.value.nodes){
  const consumers=edges.filter(e=>e.from===n.id)
  if(n.kind==='path'&&consumers.length)depths.set(n.id,Math.min(...consumers.map(e=>depths.get(e.to)!))-1)
 }
 for(const n of graph.value.nodes){
  const d=depths.get(n.id)!,row=rows.get(d)||0
  n.x=d*244;n.y=row*186
  rows.set(d,row+1)
 }
 fitRequest.value++
}
