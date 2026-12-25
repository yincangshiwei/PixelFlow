const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('long-paths')

function folder(name){
 let dir=path.join(home,name)
 for(let i=1;dir.length<310;i++)dir=path.join(dir,'第'+i+'层 中文目录 '+ 'abcdef012345'.repeat(3))
 fs.mkdirSync(dir,{recursive:true})
 return dir
}
const input=path.join(folder('输入'),'测试 素材.png')
const out=folder('输出')
const target=path.join(out,'PixelFlow_output',path.basename(input))
const prefix='\\\\?\\'
assert.ok(input.length>300&&out.length>300&&!input.startsWith(prefix)&&!out.startsWith(prefix))
// 使用 Node 提供长路径样本，避免借用待验收的引擎路径处理代码。
const sample=Buffer.from(py("from PIL import Image; import io,base64; b=io.BytesIO(); Image.new('RGBA',(83,57),(54,91,123,178)).save(b,'PNG'); print(base64.b64encode(b.getvalue()).decode())"),'base64')
fs.writeFileSync(input,sample)

async function run(){
 await launch(async({app,p,q,wait,click,label,dialogs})=>{
   await click('透明图处理')
   await click('原始素材')
   await dialogs([input])
   await click('添加文件')
   await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth===83)
   const shortened=(dir)=>{
    const root=path.parse(dir).root,parts=dir.slice(root.length).split(path.sep)
    return path.join(root,parts[0],'…',...parts.slice(-2))
   }
   assert.equal(await q('.directory').textContent(),shortened(path.dirname(input)))
   assert.equal(await q('.directory').getAttribute('title'),path.dirname(input))
   await click('列表')
   await label('搜索文件名或目录').fill('第1层')
   assert.equal(await q('.directory').textContent(),shortened(path.dirname(input)))
   await q('.file-row').click({button:'right'})
   await p.getByRole('menuitem',{name:'素材详情'}).click()
   assert.ok((await q('dialog[open]').innerText()).includes(input))
   await p.keyboard.press('Escape')
   await label('搜索文件名或目录').fill('')
   for(const [name,value] of [['宽','250'],['高','150']]){
     await label(name).fill(value)
     await label(name).press('Enter')
   }
   await q('#output-fields input[value="custom"]').check()
   await label('输出目录').fill(out)
   await dialogs(1)
   await click('确认路径')
   assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).detail),out)
   await wait(target=>document.querySelector('#output-target')?.title===target,target)
   assert.equal(await q('.target-path').getAttribute('title'),target)
   assert.equal(await q('.target-path').textContent(),path.join(shortened(path.dirname(target)),path.basename(target)))
   await click('宫格')
   await click('输出清单')
   const cells=q('tbody tr td')
   assert.equal(await cells.nth(1).textContent(),input)
   assert.equal(await cells.nth(2).textContent(),target)
   await click('返回工作区')
   await q('.actions .run').click()
   await wait(()=>document.querySelector('.actions .ok')?.textContent.includes('成功 1'))
   const png=fs.readFileSync(target)
   assert.equal(png.toString('hex',0,8),'89504e470d0a1a0a')
   assert.deepEqual([png.readUInt32BE(16),png.readUInt32BE(20)],[250,150])
   assert.deepEqual(fs.readFileSync(input),sample)
   console.log('✓ 长路径导入、授权、输出清单及实际 PNG 写出，输入 '+input.length+' 字符，成片 '+target.length+' 字符')

   await click('效果预览')
   await wait(()=>document.querySelector('.file-row img.asset')?.naturalWidth===250)
   const info=await q('.result-info').innerText()
   assert.ok(info.includes(input)&&info.includes(target)&&!info.includes(prefix))
   // 验证主进程对已提交文件的授权和路径，不打开测试目录的资源管理器窗口。
   await app.evaluate(({shell})=>{shell.showItemInFolder=file=>{global.testRevealed=file}})
   await click('显示文件')
   assert.equal(await app.evaluate(()=>global.testRevealed),target)
   // 在系统 Shell 命名空间解析同一条路径，再用文件标识验证。避免打开用户桌面的窗口。
   if(process.platform==='win32'){
     py(String.raw`
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys
shell,ole=c.OleDLL("shell32"),c.OleDLL("ole32")
directory_item,name=w.LPVOID(),w.LPWSTR()
ole.CoInitialize(None)
try:
    shell.SHParseDisplayName(sys.argv[1],None,c.byref(directory_item),0,None)
    shell.SHGetNameFromIDList(directory_item,0x80058000,c.byref(name))
    assert Path(name.value).samefile(Path(sys.argv[2]+sys.argv[1]))
finally:
    ole.CoTaskMemFree(name)
    ole.CoTaskMemFree(directory_item)
    ole.CoUninitialize()
`,target,prefix)
     console.log('✓ Windows Shell 解析长路径并定位到同一文件')
   }
   await click('与原图对比')
   await wait(()=>[...document.querySelectorAll('.half img.asset')].map(img=>img.naturalWidth).join(',')==='83,250')
   console.log('✓ 成片回读、原图对比和显示文件传参均保留普通路径')
 })
 done()
}
run().catch(e=>{console.error(e);process.exitCode=1})
