export type FavoriteGroup={id:string,name:string,tools:string[]}
export type Favorite=string|FavoriteGroup
export const keyOf=(entry:Favorite)=>typeof entry==='string'?entry:entry.id
export const flatten=(layout:Favorite[])=>layout.flatMap(entry=>typeof entry==='string'?[entry]:entry.tools)
export const folderList=(layout:Favorite[])=>layout.filter((entry):entry is FavoriteGroup=>typeof entry!=='string')

// One tool can occupy one position. A folder only contains tool IDs, never folders.
export function readFavorites(saved:unknown,allowed:readonly string[],fallback:readonly string[]):Favorite[]{
 if(!Array.isArray(saved))return [...fallback]
 const seen=new Set<string>(),names=new Set<string>(),ids=new Set<string>()
 const result:Favorite[]=[]
 function accept(id:unknown):id is string{
  if(typeof id!=='string'||id==='workflow'||seen.has(id)||!allowed.includes(id))return false
  seen.add(id)
  return true
 }
 for(const item of saved){
  if(accept(item)){result.push(item);continue}
  if(!item||!Array.isArray(item.tools))continue
  const tools=item.tools.filter(accept)
  const name=typeof item.name==='string'?item.name.trim():''
  if(!name||name.length>30||names.has(name)||typeof item.id!=='string'||!/^folder-\d+$/.test(item.id)||ids.has(item.id)){
   result.push(...tools)
   continue
  }
  names.add(name);ids.add(item.id)
  result.push({id:item.id,name,tools})
 }
 return result
}
export function locate(layout:Favorite[],key:string){
 for(const [i,item] of layout.entries()){
  if(keyOf(item)===key)return {parent:'',index:i,entry:item}
  if(typeof item!=='string'){
   const index=item.tools.indexOf(key)
   if(index>=0)return {parent:item.id,index,entry:key}
  }
 }
}
export function without(layout:Favorite[],key:string):Favorite[]{
 return layout.filter(e=>keyOf(e)!==key).map(e=>typeof e==='string'||!e.tools.includes(key)?e:
  {...e,tools:e.tools.filter(id=>id!==key)})
}
// Index is the final position in the destination after removing the source.
export function moveFavorite(layout:Favorite[],key:string,parent:string,index:number):Favorite[]{
 const source=locate(layout,key)
 if(!source||index<0||!Number.isInteger(index))return layout
 const group=parent?folderList(layout).find(g=>g.id===parent):undefined
 if(parent&&(!group||typeof source.entry!=='string'))return layout
 if(source.parent===parent&&source.index===index)return layout
 const result=without(layout,key)
 if(!group)result.splice(index,0,source.entry)
 else{
  const folder=folderList(result).find(g=>g.id===parent)!
  const tools=[...folder.tools]
  tools.splice(index,0,key)
  result[result.indexOf(folder)]={...folder,tools}
 }
 return result
}
export function dissolve(layout:Favorite[],id:string):Favorite[]{
 return layout.flatMap<Favorite>(item=>typeof item!=='string'&&item.id===id?item.tools:[item])
}
