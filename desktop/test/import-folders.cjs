// Use Chromium's drag pipeline with local paths, including a directory, in an isolated workspace.
const assert=require('node:assert/strict')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('import-folders')
const folder=path.join(home,'选择的文件夹')
const dropped=path.join(home,'拖入的文件夹')
const extra=path.join(home,'单张.png')
const onlyItems=path.join(home,'目录条目')
const mixed=path.join(home,'混合目录')
py(`from PIL import Image
from pathlib import Path
import sys
for i,p in enumerate(sys.argv[1:]):
    target=Path(p)
    target.parent.mkdir(exist_ok=True,parents=True)
    Image.new("RGB",(90+i,60),(120,50,i)).save(target)
`,path.join(folder,'同名.png'),path.join(folder,'子目录','同名.png'),
 path.join(dropped,'一','二','同名.png'),extra,path.join(onlyItems,'子目录','条目.png'),
 path.join(mixed,'混合.png'))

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
 })
 done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
