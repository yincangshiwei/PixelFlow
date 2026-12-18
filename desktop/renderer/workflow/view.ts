import {onBeforeUnmount,onMounted,reactive,ref,watch,nextTick} from 'vue'
import type {FlowNode,Kind,Edge,Port} from '../domain/workflow'
import {nodeWidth,nodeHeight} from './nodes'
import {workflowRunning} from './session'
import {add,checkpoint,connect,fitRequest,focusRequest,currentNode,graph,select,selectedEdge} from './document'

type Point={x:number,y:number}
export const inputY=(node:FlowNode,port:string)=>node.kind==='output'||node.output.enabled?(port==='path'?99:74):86
export const outputY=(node:FlowNode,port:Port)=>node.output.enabled?(port==='saved'?99:74):86
const output=(node:FlowNode,port:Port)=>({x:node.x+nodeWidth,y:node.y+outputY(node,port)})
const input=(node:FlowNode,port:string)=>({x:node.x,y:node.y+inputY(node,port)})
function curve(a:Point,b:Point){
 const d=Math.max(32,Math.min(380,Math.abs(b.x-a.x)*.48))
 return 'M '+a.x+' '+a.y+' C '+(a.x+d)+' '+a.y+' '+(b.x-d)+' '+b.y+' '+b.x+' '+b.y
}
export function wire(edge:Edge){
 const from=graph.value.nodes.find(n=>n.id===edge.from)!
 const to=graph.value.nodes.find(n=>n.id===edge.to)!
 return curve(output(from,edge.port),input(to,edge.input))
}
export function useCanvas(){
 const board=ref<HTMLElement>()
 const view=reactive({x:0,y:0,k:1})
 const draft=ref<{node:FlowNode,port:Port,end:Point}>()
 const draftPath=()=>draft.value?curve(output(draft.value.node,draft.value.port),draft.value.end):''
 let auto=true
 function fit(){
  const el=board.value
  if(!el)return
  const ns=graph.value.nodes
  const xs=ns.map(n=>n.x),ys=ns.map(n=>n.y)
  const left=ns.length?Math.min(...xs):0,top=ns.length?Math.min(...ys):0
  const w=ns.length?Math.max(...xs)+nodeWidth-left:0,h=ns.length?Math.max(...ys)+nodeHeight-top:0
  view.k=ns.length?Math.min(1.15,(el.clientWidth-80)/w,(el.clientHeight-88)/h):1
  view.x=(el.clientWidth-w*view.k)/2-left*view.k
  view.y=(el.clientHeight-h*view.k)/2-top*view.k-10
  auto=true
 }
 const observer=new ResizeObserver(()=>{if(auto)fit()})
 onMounted(()=>{observer.observe(board.value!);fit()})
 onBeforeUnmount(()=>observer.disconnect())
 watch(fitRequest,()=>{draft.value=undefined;nextTick(fit)})
 watch(focusRequest,()=>nextTick(()=>{
  const el=board.value,n=currentNode.value
  if(!el||!n)return
  draft.value=undefined
  const left=n.x*view.k+view.x,top=n.y*view.k+view.y
  if(view.k>=.7&&left>=12&&top>=10&&left+nodeWidth*view.k<el.clientWidth-12&&top+nodeHeight*view.k<el.clientHeight-26)return
  auto=false
  view.k=Math.min(Math.max(view.k,1.05),el.clientHeight/(nodeHeight+70))
  view.x=el.clientWidth/2-(n.x+nodeWidth/2)*view.k
  view.y=el.clientHeight/2-(n.y+nodeHeight/2)*view.k-12
 }))
 watch(graph,()=>{draft.value=undefined})
 function local(event?:MouseEvent){
  const r=board.value!.getBoundingClientRect()
  return event?{x:event.clientX-r.left,y:event.clientY-r.top}:{x:r.width/2,y:r.height/2}
 }
 function world(p:Point){return {x:(p.x-view.x)/view.k,y:(p.y-view.y)/view.k}}
 function zoom(k:number,event?:MouseEvent){
  const p=local(event),spot=world(p)
  view.k=Math.max(Math.min(.08,view.k),Math.min(3,k))
  view.x=p.x-spot.x*view.k;view.y=p.y-spot.y*view.k;auto=false
 }
 function wheel(e:WheelEvent){zoom(view.k*Math.exp(-Math.sign(e.deltaY)*.13),e)}
 function insert(kind:Kind,point?:Point,source?:FlowNode){
  const center=world(local())
  const pos=point??{x:center.x-nodeWidth/2,y:center.y-nodeHeight/2}
  const original=pos.x
  while(graph.value.nodes.some(n=>Math.abs(n.x-pos.x)<nodeWidth+16&&Math.abs(n.y-pos.y)<nodeHeight+16)){
   pos.x+=228
   if(pos.x>original+460){pos.x=original;pos.y+=180}
  }
  add(kind,pos.x,pos.y,source)
  if((Math.abs(pos.x+nodeWidth/2-center.x)+nodeWidth/2)*view.k>board.value!.clientWidth/2-10||
    (Math.abs(pos.y+nodeHeight/2-center.y)+nodeHeight/2)*view.k>board.value!.clientHeight/2-20){
    view.x+=(center.x-pos.x-nodeWidth/2)*view.k;view.y+=(center.y-pos.y-nodeHeight/2)*view.k
  }
  auto=false
 }
 function capture(e:PointerEvent,move:(dx:number,dy:number,e:PointerEvent)=>void,up?:(e:PointerEvent)=>void){
  const el=e.currentTarget as HTMLElement
  el.setPointerCapture(e.pointerId)
  el.onpointermove=ev=>move(ev.clientX-e.clientX,ev.clientY-e.clientY,ev)
  el.onpointerup=ev=>{up?.(ev);end()}
  el.onlostpointercapture=end
  function end(){el.onpointermove=el.onpointerup=el.onlostpointercapture=null}
 }
 function drag(e:PointerEvent,n?:FlowNode){
  if(e.button!==0&&e.button!==1)return
  draft.value=undefined
  if(n)select(n.id)
  else select()
  if(n&&workflowRunning.value)return
  const {x,y}=n??view
  let started=false
  capture(e,(dx,dy)=>{
   if(!started&&Math.hypot(dx,dy)<3)return
   if(!started&&n)checkpoint()
   started=true;auto=false
   if(n){n.x=Math.round(x+dx/view.k);n.y=Math.round(y+dy/view.k)}
   else{view.x=x+dx;view.y=y+dy}
  })
 }
 function arm(node:FlowNode,port:Port,event?:PointerEvent){
  if(workflowRunning.value||event&&event.button!==0)return
  if(draft.value?.node===node&&draft.value.port===port){draft.value=undefined;return}
  select(node.id)
  const start=output(node,port)
  draft.value={node,port,end:{...start,x:start.x+32}}
  if(!event)return
  capture(event,(_dx,_dy,e)=>track(e),e=>{
    const hit=document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-input]')
    if(hit)finish(hit.dataset.id!,hit.dataset.input!)
    else if(Math.hypot(e.clientX-event.clientX,e.clientY-event.clientY)>6)draft.value=undefined
  })
 }
 function track(event:PointerEvent){if(draft.value)draft.value.end=world(local(event))}
 function finish(to:string,port:string){
  if(workflowRunning.value)return
  if(draft.value){
   connect({from:draft.value.node.id,port:draft.value.port,to,input:port})
   draft.value=undefined
  }else{
   const match=graph.value.edges.find(e=>e.to===to&&e.input===port)
   select(match?'':to)
   selectedEdge.value=match
  }
 }
 return {board,view,fit,local,world,zoom,wheel,insert,drag,arm,track,finish,draft,draftPath}
}
