type Dependency={from:string,to:string}
type Queue={ready:string[],pending:Map<string,number>,next:Map<string,Set<string>>}

function release(queue:Queue,id:string){
  for(const target of queue.next.get(id)!){
    const count=queue.pending.get(target)!-1
    queue.pending.set(target,count)
    if(!count)queue.ready.push(target)
  }
}

export function orderedIds(ids:string[],edges:Dependency[]):string[]{
  const pending=new Map(ids.map(id=>[id,0]))
  const next=new Map(ids.map(id=>[id,new Set<string>()]))
  if(ids.some(id=>typeof id!=='string'||!id.trim()))throw Error('节点 ID 非法')
  if(next.size!==ids.length)throw Error('节点 ID 重复')
  for(const {from,to} of edges){
    if(!next.has(from)||!next.has(to))throw Error('连线的端点不存在')
    // Several input ports can depend on the same completed node.
    const targets=next.get(from)!
    if(targets.has(to))continue
    targets.add(to)
    pending.set(to,pending.get(to)!+1)
  }
  const ready=ids.filter(id=>pending.get(id)===0)
  const queue={ready,pending,next}
  for(const id of ready)release(queue,id)
  if(ready.length!==ids.length)throw Error('工作流不能有环，请断开循环连线')
  return ready
}
