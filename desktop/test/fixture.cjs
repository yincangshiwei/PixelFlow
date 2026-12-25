// 只由自动化测试使用，生产构建只打包 dist/。
const {app,dialog,BrowserWindow}=require('electron')
const path=require('node:path')
const fs=require('node:fs')
// 默认中文保持旧套件稳定；国际化套件显式模拟首次启动的系统语言。
app.getLocale=()=>process.env.PF_TEST_LOCALE||'zh-CN'
app.getPreferredSystemLanguages=()=>[process.env.PF_TEST_LOCALE||'zh-CN']
const base=process.env.PF_TEST_HOME
if(!base||!fs.existsSync(path.join(base,'.isolated')))throw Error('需要独立测试目录')
if(process.env.PF_INPUT_STATION){
 const station=require('node:child_process').execFileSync(process.env.PF_PYTHON,[
   '-B',path.resolve('../tools/acceptance/windows_input.py'),'--check'
 ],{encoding:'utf8',windowsHide:true}).trim()
 if(station!==process.env.PF_INPUT_STATION)throw Error('窗口站校验失败')
 global.inputStation=station
}
// 模板回归重启后可保留用户资料、仅改变桌面位置。两个目录均限制在夹具内。
const redirectDesktop=fs.existsSync(path.join(base,'.redirect-desktop'))
for(const key of ['appData','userData','sessionData','desktop','temp','logs']){
 const dir=path.join(base,key==='desktop'&&redirectDesktop?'重定向桌面':key)
 fs.mkdirSync(dir,{recursive:true})
 app.setPath(key,dir)
}
app.commandLine.appendSwitch('disable-gpu')
// 常规自动化窗口不可见，绝不能在用户桌面注册一个无法打开的同名托盘图标。
if(!process.env.PF_TEST_PANELS)app.commandLine.appendSwitch('no-startup-window')
if(process.env.PF_TEST_SCALE)app.commandLine.appendSwitch('force-device-scale-factor',process.env.PF_TEST_SCALE)
// 只有专用测试桌面中的托盘验收使用真实 show / focus 和后台节流。
if(process.env.PF_TRAY_DESKTOP){
 const desktop=require('node:child_process').execFileSync(process.env.PF_PYTHON,[
   '-B',path.resolve('../tools/acceptance/windows_input.py'),'--check-tray'
 ],{encoding:'utf8',windowsHide:true}).trim()
 if(desktop!==process.env.PF_TRAY_DESKTOP)throw Error('桌面不匹配')
 global.trayDesktop=desktop
 const setAppId=app.setAppUserModelId.bind(app)
 app.setAppUserModelId=id=>{
  setAppId(id)
  global.testAppId=id
 }
 // 独立桌面可正常绘制编辑器，即使无托盘测试通过 no-startup-window 启动。
 if(!process.env.PF_TEST_PANELS)app.on('browser-window-created',(_,win)=>win.once('ready-to-show',()=>win.show()))
}else{
 app.commandLine.appendSwitch('disable-background-timer-throttling')
 app.commandLine.appendSwitch('disable-renderer-backgrounding')
 app.commandLine.appendSwitch('disable-backgrounding-occluded-windows')
 BrowserWindow.prototype.show=function(){}
}
global.testDialogs=[]
global.testWarnings=[]
global.testOpenDialogs=[]
global.testSaveDialogs=[]
if(process.env.PF_TRACE_PREVIEWS){
 const {ipcMain}=require('electron')
 const handle=ipcMain.handle.bind(ipcMain)
 global.previewKinds=[]
 global.thumbnailRequests=[]
 ipcMain.handle=(channel,listener)=>handle(channel,channel!=='engine:preview.request'?listener:(event,args,...rest)=>{
  global.previewKinds.push({purpose:args.purpose,feature:args.feature_id,matting:!!args.options?.enable_matting})
  if(args.purpose==='source')global.thumbnailRequests.push({id:args.entry_id,edge:args.viewport.max_size})
  return listener(event,args,...rest)
 })
}
dialog.showErrorBox=(title,text)=>{console.error(title,text);process.exit(1)}
dialog.showMessageBox=async(_,opts)=>{
 global.testWarnings.push(opts)
 return {response:global.testDialogs.shift()??0}
}
const nativeOpen=dialog.showOpenDialog.bind(dialog)
dialog.showOpenDialog=async(...args)=>{
 global.testOpenDialogs.push(args.at(-1))
 if(global.inputStation&&global.nativePick){
  global.nativePick=false
  try{return global.nativeReply=await nativeOpen(...args)}
  catch(e){global.dialogError=e.message;throw e}
 }
 const filePaths=global.testDialogs.shift()||[]
 return {filePaths,canceled:!filePaths.length}
}
const nativeSave=dialog.showSaveDialog.bind(dialog)
dialog.showSaveDialog=async(...args)=>{
 global.testSaveDialogs.push(args.at(-1))
 if(global.trayDesktop&&global.inspectSave){
  global.inspectSave=false
  return nativeSave(...args)
 }
 const filePath=global.testDialogs.shift()
 return {filePath,canceled:!filePath}
}
import('../dist/main.mjs').catch(e=>{console.error(e);process.exit(1)})
