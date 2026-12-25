// 由 python tools/acceptance/windows_input.py 启动。只能在专用窗口站内运行。
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {pathToFileURL}=require('node:url')
const {execFileSync}=require('node:child_process')
const {suite}=require('./support.cjs')

function input(mode,content){
 return execFileSync(process.env.PF_PYTHON,[
  '-B',path.resolve('../tools/acceptance/windows_input.py'),mode
 ],{encoding:'utf8',input:content?JSON.stringify(content):'',windowsHide:true}).trim()
}

assert.match(input('--check'),/^PFTest_[a-f0-9]{32}$/)
const {home,py,window:launch,done}=suite('input')
const src=path.join(home,'本地素材')
const html=path.join(home,'图片页面.html')
const file=i=>path.join(src,'组 '+i,'同名.png')
const url=i=>pathToFileURL(file(i)).href
py("from PIL import Image; import sys,pathlib; root=pathlib.Path(sys.argv[1]);\nfor i in range(10):\n p=root/f'组 {i}';p.mkdir(parents=True);Image.new('RGB',(100+i,65),(i*12,44,70)).save(p/'同名.png')",src)
const embedded=i=>'<img src="data:image/png;base64,'+fs.readFileSync(file(i)).toString('base64')+'">'
fs.writeFileSync(html,embedded(7))

async function run(){
 await launch(async({app,p,q,click,wait,dialogs})=>{
  if(!await app.evaluate(()=>global.inputStation===process.env.PF_INPUT_STATION))throw Error('窗口站不匹配')
  const workspace=path.join(await app.evaluate(({app})=>app.getPath('userData')),'workspace')
  assert.ok(workspace.startsWith(home+path.sep))
  const dump=()=>app.evaluate(async({clipboard})=>(await clipboard.read()).map(item=>item.types))
  const paste=async(payload,count)=>{
   input('--fill',payload)
   console.log('粘贴',count,await dump())
   await p.evaluate(()=>document.activeElement.blur())
   await p.keyboard.press('Control+v')
   await wait(n=>document.querySelectorAll('.file-row').length>=n,count)
   await wait(n=>Array.from(document.querySelectorAll('.file-row img.asset')).filter(el=>el.naturalWidth).length>=n,count)
   assert.equal(await q('.file-row').count(),count)
  }
  await p.evaluate(()=>{
    window.pasteKinds=[]
    window.addEventListener('paste',e=>window.pasteKinds.push([e.isTrusted,e.defaultPrevented,e.clipboardData.files.length]))
  })
  await click('原始素材')
  const widths=()=>q('.file-row img.asset').evaluateAll(els=>els.map(el=>el.naturalWidth).sort((a,b)=>a-b))
  await paste({files:[file(1)],bitmap:[44,37],html:embedded(2),text:file(3)},1)
  assert.deepEqual(await widths(),[101])
  assert.ok(!fs.existsSync(path.join(workspace,'cache','clipboard')))
  await paste({files:[path.join(home,'不存在.png')],bitmap:[44,37],html:embedded(2),text:file(3)},2)
  assert.deepEqual(await widths(),[44,101])
  await paste({html:embedded(2),text:file(3)},3)
  assert.deepEqual(await widths(),[44,101,102])
  await paste({text:'"'+file(3)+'"\r\n'+url(4)+'\r\n'+url(3)+'\r\n'+file(1)},5)
  assert.deepEqual(await widths(),[44,101,102,103,104])
  await paste({files:[path.dirname(file(5))],text:file(6)},6)
  assert.deepEqual(await widths(),[44,101,102,103,104,105])
  console.log('✓ 文件优先、位图回退、网页、引号路径、file URL、文件夹和重复路径')
  input('--fill',{text:file(8)})
  const search=p.locator('input[type=search]').first()
  await search.focus()
  await p.keyboard.press('Control+v')
  assert.equal(await search.inputValue(),file(8))
  await search.fill('')
  assert.equal(await q('.file-row').count(),6)
  const events=await p.evaluate(()=>window.pasteKinds)
  assert.ok(events.slice(0,5).every(([trusted,used])=>trusted&&used))
  assert.deepEqual(events.at(-1).slice(0,2),[true,false])
  await assert.rejects(p.evaluate(()=>window.pixelHost.pasteFiles([])),/粘贴快捷键/)
  console.log('✓ 输入框原生粘贴，拒绝没有用户动作的剪贴板读取请求')
  await p.evaluate(()=>{const el=document.createElement('input');el.type='file';el.multiple=true;el.id='test-files';el.hidden=true;document.body.append(el)})
  await q('#test-files').setInputFiles([file(6),file(1),html])
  await p.evaluate(()=>{
    const dataTransfer=new DataTransfer()
    for(const file of document.querySelector('#test-files').files)dataTransfer.items.add(file)
    for(const type of ['dragover','drop'])document.querySelector('.feature-nav').dispatchEvent(
      new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer}))
  })
  await wait(()=>document.querySelectorAll('.file-row').length===8)
  console.log('✓ 拖入真实路径的同名文件和文档，整批去重')
  for(const [name,target,count] of [['添加文件',file(8),9],['文件夹',path.dirname(file(9)),10],['选择文件夹',src,10]]){
    if(name==='选择文件夹'){
      await dialogs(1)
      await click('清空工作区')
      await wait(()=>!document.querySelector('.file-row'))
    }
    const pid=await app.evaluate(()=>{global.nativePick=true;return process.pid})
    await click(name)
    try{input('--choose',{pid,root:home,path:target})}
    catch(error){console.log('对话框状态',await app.evaluate(()=>[global.nativePick,global.dialogError]));throw error}
    await wait(count=>document.querySelectorAll('.file-row').length===count,count).catch(async err=>{
       console.log('原生对话框结果',await app.evaluate(()=>[global.nativeReply,global.dialogError]));throw err
    })
    console.log('✓ 原生对话框',name)
  }
 })
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
