import {ref,onBeforeUnmount,onMounted} from 'vue'
import {layerIndex,inspectorHidden} from './editor'
import type {Layer} from '../domain/catalog'

export const editingPageLayers=ref(false)
// 仅正在编辑的效果区提供实测位置，节点参数和总览继续沿用本地估算。
export const canvasOrigin=ref<(layer:Layer)=>{left:number,top:number}|undefined>()
type Handler=(event:MouseEvent|KeyboardEvent,index:number)=>void
let openMenu:Handler|undefined

// Only the active feature owns an editor. Forward canvas actions to that same editor.
export function registerLayerMenu(handler:Handler){
 onMounted(()=>{openMenu=handler})
 onBeforeUnmount(()=>{if(openMenu===handler)openMenu=undefined})
}
export function pickLayer(index:number,event?:MouseEvent){
 editingPageLayers.value=true
 layerIndex.value=index
 if(event){
  inspectorHidden.value=false
  openMenu?.(event,index)
 }
}
