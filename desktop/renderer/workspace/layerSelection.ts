import {ref,onBeforeUnmount,onMounted} from 'vue'
import {layerIndex,inspectorHidden} from './editor'

export const editingPageLayers=ref(false)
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
