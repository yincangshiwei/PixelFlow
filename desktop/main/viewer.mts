import {clipboard,ClipboardItem,dialog,screen,type Rectangle} from 'electron'
import {randomUUID} from 'node:crypto'
import {basename,extname,join} from 'node:path'
import {readFile} from 'node:fs/promises'
import type {Preview} from '../../contracts/responses.mts'
import type {ViewerEvent,ViewerItem,ViewerLabels} from '../windows.mts'
import {describeError} from '../diagnostics.mts'
import type {EngineClient} from './engine-client.mts'
import {type Grants,pathKey} from './permissions.mts'
import {panel} from './auxiliary.mts'
import {t} from './native-i18n.mts'

function labels():ViewerLabels{
  return {edit:t('编辑'),previous:t('上一张'),next:t('下一张'),pin:t('钉住到桌面'),unpin:t('取消钉住'),
    close:t('关闭'),hide:t('隐藏看图窗口'),save:t('另存原图'),copy:t('复制预览图'),fit:t('适应窗口'),
    hint:t('双击编辑 · 滚轮缩放 · 拖动移动 · P 钉住'),loading:t('加载图片中…'),failed:t('图片加载失败')}
}

type View=ReturnType<typeof panel>&{
  slot:string,revision:number,item:ViewerItem,pinned:boolean,preview?:Preview,error?:string,busy?:boolean
  placement?:Rectangle
}

// Windows 在分数缩放下向外取整窗口边界。使用同一组逻辑尺寸，位移对齐到整物理像素，
// 避免 setPosition 每次都重用已经向上取整的宽高。
function dragBounds(origin:Rectangle,dx:number,dy:number){
  const {width,height}=origin
  const display=screen.getDisplayMatching({...origin,x:origin.x+dx,y:origin.y+dy})
  const area=display.workArea
  const grid=process.platform==='win32'?[1,2,3,4,5,8,10].find(n=>Number.isInteger(n*display.scaleFactor))??1:1
  const offset=(d:number)=>Math.round(d/grid)*grid
  return {width,height,
    x:origin.x+offset(Math.max(area.x-width+72,Math.min(origin.x+dx,area.x+area.width-72))-origin.x),
    y:origin.y+offset(Math.max(area.y,Math.min(origin.y+dy,area.y+area.height-48))-origin.y)}
}

export function createViewers(data:string,engine:EngineClient,grants:Grants,register:(preview:Preview)=>void,
                              notify:(event:ViewerEvent)=>void,changed:()=>void,hasTray:()=>boolean){
  const views=new Map<number,View>()
  function update(view:View){
    const {item,preview,revision,pinned,error}=view
    view.send({kind:'viewer',revision,pinned,name:basename(item.path),labels:labels(),error,
      index:item.index,count:item.count,width:preview?.width,height:preview?.height,
      url:preview?'pf-preview://image/'+preview.resource_id:undefined})
  }
  function request({item,slot,revision}:View){
    return engine.request('preview.request',{entry_id:item.id,source_version:item.version,
      feature_id:'basic_process',schema_version:1,purpose:'source',options:{},viewport:{max_size:4096},slot,revision})
  }
  async function exportImage(view:View,save:boolean){
    const {win,preview,item,revision}=view
    if(!preview||view.busy)return
    view.busy=true
    const notice=(text:string)=>{if(view.revision===revision)view.send({kind:'notice',text})}
    try{
      if(!save){
        // 只读引擎已生成的 PNG。缓存被回收时按原版本重取，不复制屏幕上的浮层。
        const read=(id:string)=>readFile(join(data,'cache','previews',id+'.png'))
        const png=await read(preview.resource_id).catch(async()=>read((await request(view)).resource_id))
        if(win.isDestroyed()||revision!==view.revision)return
        await clipboard.write([new ClipboardItem({'image/png':new Blob([new Uint8Array(png)],{type:'image/png'})})])
        notice(t('已复制预览图'))
        return
      }
      const ext=extname(item.path)
      const result=await dialog.showSaveDialog(win,{title:t('另存原图'),
        defaultPath:item.path,filters:[{name:t('原始图片'),extensions:[ext.slice(1)]}]})
      if(result.canceled||!result.filePath||win.isDestroyed())return
      if(extname(result.filePath).toLowerCase()!==ext.toLowerCase())throw Error(t('请保留扩展名 {0}',[ext]))
      if(pathKey(result.filePath)===pathKey(item.path))throw Error(t('请选择其他文件夹或修改文件名，保留原图'))
      grants.require(item.path,'assets')
      // 与素材管理共用源版本核验、临时文件回读和排他提交，避免重复编码。
      const copy=await engine.request('file.manage',{action:'copy',entry_id:item.id,path:item.path,
        source_version:item.version,destination:result.filePath})
      grants.revealable.add(pathKey(copy.path))
      notice(t('已另存原图'))
    }catch(error){
      notice((error as NodeJS.ErrnoException).code==='EEXIST'?t('另存请选择新文件名'):describeError(error))
    }finally{view.busy=false}
  }
  function action(view:View,key:string,revision?:number){
    const {win,item}=view
    if(revision!==view.revision||win.isDestroyed())return
    if(key==='close')win.close()
    else if(key==='hide'){
      if(hasTray())win.hide()
      else win.minimize()
    }else if(key==='pin'){
      view.pinned=!view.pinned
      win.setAlwaysOnTop(view.pinned,'floating')
      update(view)
    }else if(key==='copy'||key==='save')void exportImage(view,key==='save')
    else if(key==='edit'||(!view.pinned&&(key==='previous'||key==='next'))){
      notify({id:item.id,viewer:win.id,action:key})
      if(key==='edit'&&!view.pinned)win.close()
    }
  }
  function create(item:ViewerItem){
    const area=screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea
    const width=Math.min(1000,Math.floor(area.width*.7)),height=Math.min(800,Math.floor(area.height*.76))
    const offset=(views.size%6)*24
    const view:View={...panel({width,height,minWidth:300,minHeight:180,backgroundColor:'#13171b',
      x:area.x+Math.min(area.width-width,Math.floor((area.width-width)/2)+offset),
      y:area.y+Math.min(area.height-height,Math.floor((area.height-height)/2)+offset)},
      (key,seq)=>action(view,key,seq)),slot:randomUUID(),revision:0,item,pinned:false}
    const {win}=view
    views.set(win.id,view)
    let origin:Rectangle|undefined
    win.on('will-resize',()=>{view.placement=origin=undefined})
    win.webContents.ipc.on('panel:move',(event,dx,dy,start)=>{
      if(event.senderFrame!==win.webContents.mainFrame||!Number.isSafeInteger(dx)||!Number.isSafeInteger(dy)||
         Math.abs(dx)>100000||Math.abs(dy)>100000||win.isMaximized())return
      if(start===true){
        const bounds=win.getBounds()
        origin={...bounds,width:view.placement?.width??bounds.width,height:view.placement?.height??bounds.height}
        return
      }
      if(!origin)return
      const next=dragBounds(origin,dx,dy)
      if(view.placement?.x===next.x&&view.placement.y===next.y)return
      win.setBounds(next)
      view.placement=next
    })
    const id=win.id
    win.once('closed',()=>{views.delete(id);changed()})
    changed()
    return view
  }
  async function open(item:ViewerItem){
    grants.require(item.path,'assets')
    if(!grants.revealable.has(pathKey(item.path))||typeof item.id!=='string'||typeof item.version!=='string'||
       !Number.isSafeInteger(item.index)||!Number.isSafeInteger(item.count)||item.index<0||item.index>=item.count)
      throw Error(t('未登记的文件'))
    const current=item.viewer===undefined?[...views.values()].find(view=>!view.pinned):views.get(item.viewer)
    if(item.viewer!==undefined&&(!current||current.pinned))return
    const view=current??create(item)
    if(view.busy)return
    const first=view.revision===0,revision=++view.revision
    view.item=item
    view.preview=undefined
    view.error=undefined
    const {win}=view
    const stale=()=>win.isDestroyed()||revision!==view.revision
    try{await view.ready}catch(error){if(!win.isDestroyed())win.destroy();throw error}
    if(stale())return
    win.setTitle(basename(item.path))
    update(view)
    if(win.isMinimized())win.restore()
    win.show();win.focus()
    try{
      const result=await request(view)
      if(stale())return
      register(result)
      view.preview=result
      if(first){
        const area=screen.getDisplayMatching(win.getBounds()).workArea
        const scale=Math.min(area.width*.74/result.width,area.height*.8/result.height)
        const width=Math.max(300,Math.round(result.width*scale)),height=Math.max(180,Math.round(result.height*scale))
        const old=win.getBounds()
        view.placement={width,height,x:Math.round(old.x+(old.width-width)/2),y:Math.round(old.y+(old.height-height)/2)}
        win.setBounds(view.placement)
      }
    }catch(error){if(stale())return;view.error=describeError(error)}
    update(view)
  }
  return {open,
    count:()=>views.size,
    refresh:()=>views.forEach(update),
    hide:()=>views.forEach(({win})=>win.hide()),
    show:()=>views.forEach(({win})=>{if(win.isMinimized())win.restore();win.showInactive()}),
    close:()=>views.forEach(({win})=>win.destroy()),
  }
}
