export function defaults(_tool:string):Record<string,any>{
  return {similar:true,threshold:98}
}

export type Match={
  entry_id:string, group:number, keep:boolean, match:'unique'|'file'|'pixels'|'similar'|'best'|'error',
  peer?:string, similarity?:number, reason?:'quality'|'order', error?:string,
  width:number, height:number, clarity:number, bytes_only:boolean
}

export function comparisons(rows:Match[]){
  const byId=new Map(rows.map(row=>[row.entry_id,row]))
  const groups=new Map<number,Match[]>()
  for(const row of rows){
    if(!row.group)continue
    if(!groups.has(row.group))groups.set(row.group,[])
    groups.get(row.group)!.push(row)
  }
  return [...groups.values()].map(members=>{
    // 若近似图本身有完全相同的副本，比较这一对时显示它实际对应的原图。
    const pairs=members.filter(row=>row.peer).map(row=>[byId.get(row.peer!)!,row])
    return {members,pairs}
  })
}
