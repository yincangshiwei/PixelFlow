import {full,type Item} from '../domain/catalog'
import {visible,clearFilter} from '../workspace/gallery'
import {items} from '../workspace/materials'
import {enterEdit,switchMode} from '../workspace/single'
import {directory,singleMode,singleBusy} from '../workspace/mode'
import {inform,message} from '../shared/browser'
import {t} from '../i18n'
import {trackPreview,changingRuntime} from './pending'

// 翻页采用当前排序与筛选，不把几万张素材的完整路径表发给每个看图窗口。
export function openFloating(item:Item,viewer?:number):void{
  if(changingRuntime.value)return inform(t('正在切换运行环境，请稍后重试'))
  const index=visible.value.findIndex(row=>row.id===item.id)
  void trackPreview(window.pixelHost.openViewer({
    id:item.id,path:full(item),version:item.version||'missing',viewer,
    index:Math.max(index,0),count:index<0?1:visible.value.length,
  })).catch(error=>inform(message(error)))
}

window.pixelHost.onViewer(({id,viewer,action})=>{
  const item=items.value.find(row=>row.id===id)
  if(!item)return inform(t('该素材已移出列表'))
  if(action==='edit'){
    if(!singleMode.value)switchMode(true)
    if(!singleMode.value||singleBusy.value)return inform(t('请等待当前任务完成'))
    if(!visible.value.some(row=>row.id===id)){directory.value='';clearFilter()}
    return enterEdit(item)
  }
  const rows=visible.value,index=rows.findIndex(row=>row.id===id)
  if(index<0)return inform(t('该素材不在当前视图中'))
  const next=rows[index+(action==='next'?1:-1)]
  if(next)openFloating(next,viewer)
})
