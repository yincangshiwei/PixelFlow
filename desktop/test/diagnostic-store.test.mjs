import {test} from 'node:test'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {existsSync,linkSync,mkdirSync,mkdtempSync,readFileSync,readdirSync,realpathSync,rmSync,
  renameSync,statSync,symlinkSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {DiagnosticStore} from '../main/diagnostic-store.mts'

const MiB=1024*1024
function setup(t){
  const dir=realpathSync(mkdtempSync(join(tmpdir(),'PixelFlow 日志-')))
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  const data=join(dir,'workspace'),logs=join(data,'logs'),zip=join(dir,'诊断包.zip')
  return {dir,data,logs,zip,store:new DiagnosticStore(data)}
}
function readBundle(path){
  // 与桌面端独立的 ZIP 实现，逐个验证目录、解压内容、CRC 和 UTF-8。
  const code=[
    'import sys, zipfile, json',
    'with zipfile.ZipFile(sys.argv[1]) as z:',
    '    assert z.testzip() is None',
    '    print(json.dumps({n:z.read(n).decode("utf8")[-2000:] for n in z.namelist()}))',
  ].join('\n')
  return JSON.parse(execFileSync(process.env.PF_PYTHON||'python',['-B','-X','utf8','-c',code,path],{
    encoding:'utf8',windowsHide:true,
  }))
}
test('按进程即时写入、隐藏凭据，详细开关能跨重启持久化',t=>{
  const {store,logs,data}=setup(t)
  assert.deepEqual(store.status(),{directory:logs,verbose:false,archives:0,archiveBytes:0})
  store.write('desktop','DEBUG','off')
  assert.equal(existsSync(join(logs,'desktop.log')),false)
  store.setVerbose(true)
  const restored=new DiagnosticStore(data)
  assert.equal(restored.verbose,true)
  for(const file of ['desktop','renderer','crash']){
    restored.write(file,'DEBUG','工作台\nAuthorization: Bearer PRIVATE\nhttps://user:pwd@abc.test/?sig=PRIVATE')
    const text=readFileSync(join(logs,file+'.log'),'utf8')
    assert.match(text,/DEBUG 工作台/)
    assert.doesNotMatch(text,/PRIVATE|user:pwd/)
  }
  restored.setVerbose(false)
  assert.equal(new DiagnosticStore(data).verbose,false)
})

test('清理跳过确认窗口出现之后新轮转的日志',t=>{
  const {store,logs}=setup(t)
  const active=join(logs,'desktop.log')
  writeFileSync(active+'.1','old backup')
  writeFileSync(active,'current')
  const confirmed=store.archiveSnapshot()
  renameSync(active+'.1',active+'.2')
  renameSync(active,active+'.1')
  assert.equal(store.clearArchives(confirmed),0)
  assert.equal(readFileSync(active+'.1','utf8'),'current')
  assert.equal(store.status().archives,2)
})
test('4 MiB 日志轮转两份，清理只移除已知的常规诊断备份',t=>{
  const {store,logs}=setup(t)
  const name=join(logs,'desktop.log')
  for(const letter of ['a','b','c']){
    writeFileSync(name,Buffer.alloc(4*MiB,letter))
    store.write('desktop','ERROR','last error')
  }
  assert.match(readFileSync(name,'utf8'),/last error/)
  assert.equal(readFileSync(name+'.1','utf8')[0],'c')
  assert.equal(readFileSync(name+'.2','utf8')[0],'b')
  assert.equal(existsSync(name+'.3'),false)
  writeFileSync(join(logs,'app.log.4'),'old')
  mkdirSync(join(logs,'models.log.1'))
  mkdirSync(join(logs,'upscale','jobs'),{recursive:true})
  for(const file of ['desktop.log.3','debug.log.1.old','other.log.1','upscale/jobs/a.jsonl'])
    writeFileSync(join(logs,file),'keep')
  assert.equal(store.status().archiveBytes,8*MiB+3)
  assert.equal(store.clearArchives(),3)
  assert.equal(store.clearArchives(),0)
  assert.equal(store.status().archives,0)
  assert.equal(statSync(join(logs,'models.log.1')).isDirectory(),true)
  for(const file of ['desktop.log.3','debug.log.1.old','other.log.1','upscale/jobs/a.jsonl'])
    assert.equal(readFileSync(join(logs,file),'utf8'),'keep')
  assert.match(readFileSync(name,'utf8'),/last error/)
})

test('ZIP 只收诊断白名单、版本摘要和脱敏后的日志，避免覆盖既有文件',async t=>{
  const {store,logs,zip,dir}=setup(t)
  for(const name of ['app.log','maintenance-trace.log.2','models.log','debug.log','crash.log'])
    writeFileSync(join(logs,name),'model token=PRIVATE\nTraceback 模拟\n')
  for(const name of ['profile.json','current.log','debug.log.3','desktop.log.0'])
    writeFileSync(join(logs,name),'PRIVATE')
  mkdirSync(join(logs,'runtime'))
  writeFileSync(join(logs,'runtime','app.log'),'PRIVATE')
  const metadata={product:'PixelFlow',version:'2.0.0-rc.5',packaged:'false'}
  assert.equal(await store.exportZip(zip,{...metadata,hostname:'PRIVATE',path:dir,platform:'C:\\PRIVATE'}),5)
  const bundle=readBundle(zip)
  assert.deepEqual(Object.keys(bundle).sort(),['app.log','crash.log','debug.log','maintenance-trace.log.2','models.log','summary.json'])
  assert.deepEqual(JSON.parse(bundle['summary.json']).metadata,metadata)
  assert.doesNotMatch(JSON.stringify(bundle),/PRIVATE/)
  assert.match(bundle['models.log'],/Traceback 模拟/)
  assert.match(readFileSync(join(logs,'debug.log'),'utf8'),/PRIVATE/)
  const prior=readFileSync(zip)
  await assert.rejects(store.exportZip(zip,{}),{code:'EEXIST'})
  assert.deepEqual(readFileSync(zip),prior)
  await assert.rejects(store.exportZip(join(dir,'other.txt'),{}))
  assert.equal(readdirSync(dir).some(name=>name.endsWith('.tmp')),false)
})

test('导出超限时优先当前日志，丢弃半行并标记不完整或省略的文件',async t=>{
  const {store,zip,logs}=setup(t)
  const block=Buffer.from(('x'.repeat(1023)+'\n').repeat(8*1024))
  for(const file of ['desktop.log','renderer.log','debug.log'])writeFileSync(join(logs,file),block)
  writeFileSync(join(logs,'crash.log'),Buffer.concat([Buffer.from('token='),block,Buffer.from('last line')]))
  writeFileSync(join(logs,'app.log.1'),'older')
  assert.equal(await store.exportZip(zip,{}),4)
  const bundle=readBundle(zip)
  const report=JSON.parse(bundle['summary.json'])
  assert.deepEqual(report.partial,['crash.log'])
  assert.deepEqual(report.omitted,['app.log.1'])
  assert.match(bundle['crash.log'],/last line$/)
})

test('并发导出同一路径只发布一份有效压缩包，超长行不影响相邻堆栈',async t=>{
  const {store,dir,logs,zip}=setup(t)
  writeFileSync(join(logs,'debug.log'),'Traceback\n'+'x'.repeat(300*1024)+'\nValueError')
  const results=await Promise.allSettled([store.exportZip(zip,{}),store.exportZip(zip,{})])
  assert.equal(results.filter(r=>r.status==='fulfilled').length,1)
  assert.equal(results.find(r=>r.status==='rejected')?.reason?.code,'EEXIST')
  assert.equal(readdirSync(dir).some(name=>name.endsWith('.tmp')),false)
  const bundle=readBundle(zip)
  assert.deepEqual(JSON.parse(bundle['summary.json']).partial,['debug.log'])
  assert.match(bundle['debug.log'],/^Traceback\n\[oversized line omitted\]\nValueError$/)
})

test('硬链接不能用作诊断日志、归档或清理目标',async t=>{
  const {store,logs,zip,dir}=setup(t)
  const original=join(dir,'other.txt')
  writeFileSync(original,'PRIVATE')
  try{for(const name of ['desktop.log','app.log.1'])linkSync(original,join(logs,name))}
  catch(e){
    if(['EPERM','EACCES','ENOTSUP'].includes(e.code)){t.skip('当前环境不允许硬链接');return}
    throw e
  }
  store.write('desktop','ERROR','tried')
  assert.equal(store.clearArchives(),0)
  assert.equal(await store.exportZip(zip,{}),0)
  assert.deepEqual(Object.keys(readBundle(zip)),['summary.json'])
  assert.equal(statSync(original).nlink,3)
  assert.equal(readFileSync(original,'utf8'),'PRIVATE')
})

test('无效的诊断目录不妨碍启动和写日志的调用方，显式的管理操作提示失败',async t=>{
  const {dir,zip}=setup(t)
  const bad=join(dir,'invalid')
  writeFileSync(bad,'original')
  for(const data of [bad,'']){
    const store=new DiagnosticStore(data)
    assert.equal(store.verbose,false)
    assert.doesNotThrow(()=>store.write('desktop','WARN','test'))
    assert.throws(()=>store.status())
    assert.throws(()=>store.setVerbose(true))
    assert.throws(()=>store.clearArchives())
    await assert.rejects(store.exportZip(zip,{}))
  }
  assert.equal(readFileSync(bad,'utf8'),'original')
  assert.equal(existsSync(zip),false)
})

test('重定向的日志目录不能写入、读取或清理，工作台仍能启动',async t=>{
  const {dir,zip}=setup(t)
  const external=join(dir,'outside'),other=join(dir,'other')
  mkdirSync(external)
  mkdirSync(other)
  writeFileSync(join(external,'app.log.1'),'original')
  try{symlinkSync(external,join(other,'logs'),process.platform==='win32'?'junction':'dir')}
  catch(e){
    if(['EPERM','EACCES','ENOTSUP'].includes(e.code)){t.skip('当前环境不允许目录链接');return}
    throw e
  }
  const store=new DiagnosticStore(other)
  store.write('crash','ERROR','test')
  assert.equal(store.verbose,false)
  assert.throws(()=>store.status())
  assert.throws(()=>store.setVerbose(true))
  assert.throws(()=>store.clearArchives())
  await assert.rejects(store.exportZip(zip,{}))
  const nested=new DiagnosticStore(join(other,'logs','nested'))
  assert.throws(()=>nested.status())
  await assert.rejects(new DiagnosticStore(join(dir,'workspace')).exportZip(join(other,'logs','test.zip'),{}))
  assert.deepEqual(readdirSync(external),['app.log.1'])
})
