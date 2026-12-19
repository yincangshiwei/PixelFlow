import {computed,ref,watch} from 'vue'
import {items,checked} from './materials'
import {directory,recursive,folderView,folderOnly} from './mode'
import {pathKey} from '../domain/plan'
import type {Item} from '../domain/catalog'

export const created=ref<string[]>([])
export const folderOf=(it:Item)=>it.origin?(it.origin.includes('剪贴板')?'@clipboard':'@extracted'):it.dir
export const leaf=(dir:string)=>dir==='@clipboard'?'剪贴板':dir==='@extracted'?'文档抽图':dir.split(/[\\/]/).at(-1)||dir
const folderKey=(dir:string)=>pathKey(dir).replaceAll('\\','/').replace(/\/$/,'')
export function within(item:Item,dir=directory.value,deep=recursive.value){
 if(!dir)return true
 const value=folderKey(folderOf(item))
 const root=folderKey(dir)
 if(dir.startsWith('@')||item.origin)return value===root
 return value===root||deep&&value.startsWith(root+'/')
}
export const folderScope=computed(()=>items.value.filter(item=>within(item)))
export type Folder={path:string,count:number,children:Folder[],parent?:Folder}
function parent(dir:string){
 if(!dir||dir.startsWith('@')||/^([a-z]:[\\/]|\/|\\\\[^\\]+\\[^\\]+\\?)$/i.test(dir))return ''
 const cut=Math.max(dir.lastIndexOf('/'),dir.lastIndexOf('\\'))
 if(cut<0)return ''
 return dir.slice(0,cut===0||cut===2&&dir[1]===':'?cut+1:cut)
}
export const tree=computed(()=>{
 const roots:Folder[]=[],nodes=new Map<string,Folder>()
 function add(path:string,depth:number){
  for(let i=0;path&&i<=depth;i++){
   const key=folderKey(path)
   if(!nodes.has(key))nodes.set(key,{path,count:0,children:[]})
   path=parent(path)
  }
 }
 for(const it of items.value)add(folderOf(it),it.rel&&!it.origin?it.rel.split('/').length:0)
 for(const path of created.value)add(path,1)
 // 分次添加时子目录可能早于父目录。只展示真实导入或创建的层级，不补出未经授权的上级。
 for(const node of nodes.values()){
  for(let dir=parent(node.path);dir&&!node.parent;dir=parent(dir))node.parent=nodes.get(folderKey(dir))
  ;(node.parent?.children??roots).push(node)
 }
 for(const item of items.value){
  for(let n=nodes.get(folderKey(folderOf(item)));n;n=n.parent)n.count++
 }
 return {roots,nodes}
})
export const folderCounts=computed(()=>{
 const counts=new Map<string,number>()
 const {nodes}=tree.value
 for(const item of items.value){
  if(!checked.value.has(item.id))continue
  for(let n=nodes.get(folderKey(folderOf(item)));n;n=n.parent)
   counts.set(n.path,(counts.get(n.path)||0)+1)
 }
 return counts
})
watch(folderView,on=>{if(!on){directory.value='';folderOnly.value=false}})
watch(directory,path=>{if(!path)folderOnly.value=false})
watch([tree,directory],([{nodes},path])=>{
 if(path)directory.value=nodes.get(folderKey(path))?.path??''
})
