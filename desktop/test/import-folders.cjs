// Use Chromium's drag pipeline with local paths, including a directory, in an isolated workspace.
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('import-folders')
const folder=path.join(home,'选择的文件夹')
const dropped=path.join(home,'拖入的文件夹')
const extra=path.join(home,'单张.png')
const onlyItems=path.join(home,'目录条目')
const mixed=path.join(home,'混合目录')
const sameNames=[path.join(folder,'同名.png'),path.join(folder,'子目录','同名.png')]
const nested=path.join(dropped,'一','二','同名.png')
const single=path.join(onlyItems,'子目录','条目.png')
py(`from PIL import Image
from pathlib import Path
import sys
for i,p in enumerate(sys.argv[1:]):
    target=Path(p)
    target.parent.mkdir(exist_ok=True,parents=True)
    Image.new("RGB",(90+i,60),(120,50,i)).save(target)
`,...sameNames,nested,extra,single,path.join(mixed,'混合.png'))

async function checkShortcuts({app,q,drop,checkRows,wait}){
 const directory=path.join(home,'相册 快捷方式.LNK')
 const photo=path.join(home,'照片.lnk')
 const missing=path.join(home,'失效.lnk')
 const broken=path.join(home,'损坏.lnk')
 const program=path.join(home,'程序.lnk')
 const executable=path.join(home,'空白.exe')
 const realFolder=path.join(home,'真实目录.lnk')
 const inside=path.join(realFolder,'原图.png')
 fs.mkdirSync(realFolder)
 fs.copyFileSync(extra,inside)
 fs.writeFileSync(broken,'invalid shortcut')
 fs.writeFileSync(executable,'')
 const links=[[directory,folder],[photo,extra],[missing,path.join(home,'不存在.png')],[program,executable],
   [path.join(folder,'不应跟随.lnk'),mixed]]
 assert.ok(await app.evaluate(({shell},pairs)=>pairs.every(([file,target])=>
   shell.writeShortcutLink(file,'create',{target})),links))
 const expected=[...sameNames,extra,single,nested,inside]
 const originals=[...expected,directory,photo].map(file=>[file,fs.readFileSync(file)])

 await drop([missing,broken,program])
 const log=await q('.log-line[title*="添加 0 张素材 · 跳过 3 项"]').getAttribute('title')
 assert.match(log,/失效\.lnk · 快捷方式目标不存在或无法访问/)
 assert.match(log,/损坏\.lnk · 无法读取快捷方式/)
 assert.match(log,/程序\.lnk · 快捷方式目标须为文件夹或支持的图片/)
 assert.equal(await q('.file-row').count(),0)

 await drop([directory,photo],2)
 await checkRows(3)
 await drop([missing])
 await wait(()=>document.querySelector('.toast')?.textContent.includes('快捷方式目标不存在或无法访问'))
 assert.equal(await q('.file-row').count(),3)
 await drop([missing,single,photo,dropped,realFolder])
 await checkRows(expected.length)
 const mixedLog=await q('.log-line[title*="添加 3 张素材 · 跳过 2 项"]').getAttribute('title')
 assert.ok(mixedLog.includes('失效.lnk')&&mixedLog.includes('已导入'))
 const paths=await q('.file-row .file-open').evaluateAll(rows=>rows.map(row=>row.title.split(' · ')[0]))
 assert.deepEqual(paths.sort(),expected.sort())
 await q('.actions .run').click()
 await wait(()=>document.querySelector('.actions .ok')?.textContent.includes('成功 6'))
 const out=path.join(home,'desktop','PixelFlow_output')
 const outputs=['同名.png','子目录/同名.png','单张.png','条目.png','一/二/同名.png','原图.png']
 py("from PIL import Image\nimport sys\nfor file in sys.argv[1:]:\n    with Image.open(file) as image: image.load()",
    ...outputs.map(file=>path.join(out,file)))
 for(const [file,bytes] of originals)assert.deepEqual(fs.readFileSync(file),bytes)
 console.log('✓ 快捷方式逐项报错后可混合导入，跳过重复目标和目录内的快捷方式，按层级写出并回读 6 张图片')
}

async function run(){
 await launch(async({app,p,q,click,dialogs,wait})=>{
  await click('原始素材')
  await dialogs([],[],[folder])
  await click('选择文件')
  await click('选择文件夹')
  await click('选择文件夹')
  const checkRows=async n=>wait(count=>document.querySelectorAll('.file-row img.asset').length===count&&
    [...document.querySelectorAll('.file-row img.asset')].every(img=>img.naturalWidth>0),n)
  await checkRows(2)
  const kinds=await app.evaluate(()=>global.testOpenDialogs.map(opts=>opts.properties))
  assert.deepEqual(kinds,[['openFile','multiSelections'],['openDirectory','multiSelections'],['openDirectory','multiSelections']])
  console.log('✓ 空白页可选择文件或文件夹，取消后可重选，递归保留两个同名文件')

  const cdp=await p.context().newCDPSession(p)
  async function drop(files,dragOperationsMask=1){
   const box=await q('.browser-content').boundingBox()
   for(const type of ['dragEnter','dragOver','drop']){
    await cdp.send('Input.dispatchDragEvent',{type,x:box.x+50,y:box.y+50,data:{items:[],files,dragOperationsMask}})
   }
  }
  await drop([dropped,extra,folder])
  await checkRows(4)
  assert.deepEqual(await q('.file-row img.asset').evaluateAll(imgs=>imgs.map(el=>el.naturalWidth).sort()),[90,91,92,93])
  console.log('✓ 混合拖入文件、嵌套目录和重复目录')

  // Simulate a source that exposes File items but omits the FileList.
  await p.evaluate(()=>window.addEventListener('drop',event=>{
    Object.defineProperty(event.dataTransfer,'files',{value:[]})
  },{capture:true,once:true}))
  await drop([onlyItems])
  await checkRows(5)
  console.log('✓ FileList 为空时仍能从拖放条目取得目录')

  await p.evaluate(()=>window.addEventListener('drop',event=>{
    const files=[...event.dataTransfer.files,new File([],'虚拟.png')]
    Object.defineProperty(event.dataTransfer,'files',{value:files})
  },{capture:true,once:true}))
  await drop([mixed],2)
  await checkRows(6)
  const warnings=await q('.log-line').evaluateAll(rows=>rows.map(row=>row.title))
  assert.ok(warnings.some(row=>row.includes('添加 1 张素材 · 跳过 1 项')&&row.includes('虚拟.png · 无法读取拖入的本机路径')))
  console.log('✓ 只允许引用的来源也可拖入目录，混合的无路径文件在日志标出')

  await p.evaluate(()=>{
    const dataTransfer=new DataTransfer()
    dataTransfer.items.add(new File([],'虚拟.png'))
    window.dispatchEvent(new DragEvent('drop',{cancelable:true,dataTransfer}))
  })
  await wait(()=>document.querySelector('.toast')?.textContent.includes('无法读取拖入的本机路径'))
  assert.equal(await q('.file-row').count(),6)
  console.log('✓ 全部缺少本机路径时提供选择器提示，素材列表保持原样')

  if(process.platform==='win32'){
   await dialogs(1)
   await click('清空工作区')
   await wait(()=>!document.querySelector('.file-row'))
   await checkShortcuts({app,q,drop,checkRows,wait})
  }
 })
 done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
