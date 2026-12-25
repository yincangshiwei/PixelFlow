// 隔离测试目录内操作真实日志和 ZIP。原生对话框由夹具控制，不打开资源管理器。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('diagnostics')
const en=require('../locales/en.json').messages
const zip=path.join(home,'诊断包.zip')

function checkBundle(){
 const bundle=JSON.parse(py(`
import json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.testzip() is None
    print(json.dumps({n:z.read(n).decode('utf8') for n in z.namelist()}))
`,zip))
 const summary=JSON.parse(bundle['summary.json'])
 assert.equal(summary.verbose,true)
 assert.ok(summary.included.includes('desktop.log'))
 assert.ok(summary.included.includes('debug.log.1'))
 assert.match(bundle['debug.log.1'],/示例异常/)
 assert.doesNotMatch(JSON.stringify(bundle),/PF_TEST_SECRET|PF_PRIVATE_HISTORY/)
}
async function fits(q){
 for(const selector of ['dialog[open] .dialog-content','.settings-pages','.diagnostics-settings']){
  assert.ok(await q(selector).evaluate(el=>el.scrollWidth<=el.clientWidth+1),selector)
 }
}
async function run(){
 await launch(async({app,p,q,button,click,dialogs,label,size,wait})=>{
  const profile=await app.evaluate(({app,shell,BrowserWindow})=>{
   BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false)
   shell.openPath=async directory=>{global.testLogDirectory=directory;return ''}
   return app.getPath('userData')
  })
  assert.ok(profile.startsWith(home+path.sep))
  const logs=path.join(profile,'workspace','logs')
  const panel=q('.diagnostics-settings')
  const ready=()=>q('.diagnostics-settings[aria-busy="false"] input:enabled').waitFor()
  const result=text=>panel.getByRole('status').filter({hasText:text}).waitFor()
  await p.keyboard.press('Control+k')
  await label('搜索工具').fill('后台日志')
  await label('搜索工具').press('Enter')
  await ready()
  assert.equal(await panel.locator('.directory').textContent(),logs)
  assert.equal(await label('详细调试').isChecked(),false)
  assert.ok(await button('清理历史备份').isDisabled())
  await fits(q)
  await click('打开日志目录')
  await ready()
  assert.equal(await app.evaluate(()=>global.testLogDirectory),logs)

  const backup=path.join(logs,'debug.log.1')
  const history=path.join(logs,'upscale','jobs','test.jsonl')
  const unknown=path.join(logs,'other.log.1')
  fs.mkdirSync(path.dirname(history),{recursive:true})
  fs.writeFileSync(backup,'示例异常\nAuthorization: Bearer PF_TEST_SECRET\n',{flag:'wx'})
  for(const file of [history,unknown])fs.writeFileSync(file,'{"tag":"PF_PRIVATE_HISTORY"}\n',{flag:'wx'})
  await click('刷新状态')
  await panel.getByText('1 份 · '+fs.statSync(backup).size+' B').waitFor()
  await label('详细调试').click()
  await q('.diagnostics-settings input:enabled:checked').waitFor()

  await dialogs('',zip,zip)
  await click('导出诊断包')
  await result('操作已取消')
  assert.ok(!fs.existsSync(zip))
  await click('导出诊断包')
  await result(zip)
  checkBundle()
  const saved=fs.readFileSync(zip)
  await click('导出诊断包')
  await panel.getByRole('alert').filter({hasText:'请选择新的 ZIP 文件名'}).waitFor()
  assert.deepEqual(fs.readFileSync(zip),saved)

  await dialogs(0,1)
  await click('清理历史备份')
  await result('操作已取消')
  assert.ok(fs.existsSync(backup))
  assert.equal(await app.evaluate(()=>global.testWarnings.at(-1).defaultId),0)
  await click('清理历史备份')
  await result('已清理 1 份历史备份')
  assert.ok(await button('清理历史备份').isDisabled())
  assert.ok(!fs.existsSync(backup))
  assert.ok(fs.existsSync(path.join(logs,'desktop.log')))
  for(const file of [history,unknown])assert.match(fs.readFileSync(file,'utf8'),/PF_PRIVATE_HISTORY/)
  assert.deepEqual(fs.readFileSync(zip),saved)
  assert.deepEqual(await app.evaluate(()=>global.testDialogs),[])
  console.log('✓ 工具搜索、日志目录、调试开关、ZIP 脱敏与防覆盖、取消、清理范围')

  await size(940,480)
  await wait(()=>Math.abs(innerHeight-640)<=1)
  await fits(q)
  await q('.settings-pages button').first().click()
  await q('.language-settings select').selectOption('en')
  await wait(()=>document.documentElement.lang==='en')
  await click(en['诊断与日志'])
  await ready()
  await fits(q)
  assert.doesNotMatch((await panel.innerText()).replace(logs,''),/\p{Script=Han}/u)
  assert.ok(await label(en['详细调试']).isChecked())
  assert.ok(await button(en['清理历史备份']).isDisabled())
  await click(en['关闭'])
 })
 await launch(async({q,label,click})=>{
  await q('.settings-trigger').click()
  await click(en['诊断与日志'])
  await q('.diagnostics-settings input:enabled:checked').waitFor()
  await label(en['详细调试']).click()
  await q('.diagnostics-settings input:enabled:not(:checked)').waitFor()
  await click(en['关闭'])
  console.log('✓ 宽窄窗口、中英文切换、重启保留详细调试与关闭')
 })
 done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
