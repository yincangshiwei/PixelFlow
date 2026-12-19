import assert from 'node:assert/strict'
import {test} from 'node:test'
import {mkdirSync,mkdtempSync,readFileSync,realpathSync,rmSync,statSync,utimesSync,writeFileSync} from 'node:fs'
import {dirname,join,sep} from 'node:path'
import {tmpdir} from 'node:os'
import {pathToFileURL} from 'node:url'
import {readProduct} from '../scripts/branding.mjs'
import {syncDesktopVersion} from '../scripts/sync-version.mjs'

function checkout(t){
  const dir=mkdtempSync(join(tmpdir(),'pf-version-'))
  t.after(()=>{
    assert.equal(dirname(realpathSync(dir)),realpathSync(tmpdir()))
    rmSync(dir,{recursive:true,force:true})
  })
  const root=pathToFileURL(dir+sep)
  const desktop=join(dir,'desktop')
  mkdirSync(desktop)
  const pkg=join(desktop,'package.json'),lock=join(desktop,'package-lock.json')
  const project={name:'pixelflow-desktop',version:'1.0.0',dependencies:{example:'1.0.0'}}
  const locked={name:project.name,version:'1.0.0',lockfileVersion:3,
    packages:{'':project,'node_modules/example':{version:'1.0.0',integrity:'original'}}}
  writeFileSync(pkg,JSON.stringify(project,null,2)+'\n')
  writeFileSync(lock,JSON.stringify(locked,null,2).replaceAll('\n','\r\n')+'\r\n')
  const source=readFileSync(new URL('../../config.py',import.meta.url),'utf8')
  function build(assignment){
    writeFileSync(join(dir,'config.py'),source.replace(/^APP_VERSION[ \t]*=.*$/m,assignment))
    const product=readProduct(root,'standard',join(dir,'unused.json'))
    syncDesktopVersion(root,product.VERSION)
  }
  return {pkg,lock,build}
}

test('从 config.py 同步正式版和预发布版，仅更新 npm 项目三处版本，保留依赖和换行',t=>{
  const {pkg,lock,build}=checkout(t)
  for(const version of ['2.0.0-rc.2','2.0.0','1.0.0']){
    build(`APP_VERSION = "${version}" # 当前发行版`)
    const manifest=readFileSync(pkg,'utf8'),raw=readFileSync(lock,'utf8')
    const data=JSON.parse(raw)
    assert.equal(JSON.parse(manifest).version,version)
    assert.equal(data.version,version)
    assert.equal(data.packages[''].version,version)
    assert.equal(data.packages[''].dependencies.example,'1.0.0')
    assert.deepEqual(data.packages['node_modules/example'],{version:'1.0.0',integrity:'original'})
    assert.ok(!manifest.includes('\r'))
    assert.ok(raw.endsWith('\r\n')&&!raw.replaceAll('\r\n','').includes('\n'))
  }
})

test('单处锁文件版本滞后时修复，已一致的文件不重写',t=>{
  const {pkg,lock,build}=checkout(t)
  const prior=new Date('2021-01-01T00:00:00Z')
  utimesSync(pkg,prior,prior)
  const data=JSON.parse(readFileSync(lock,'utf8'))
  data.packages[''].version='0.1.0'
  writeFileSync(lock,JSON.stringify(data))
  build("APP_VERSION = '1.0.0'")
  assert.equal(JSON.parse(readFileSync(lock,'utf8')).packages[''].version,'1.0.0')
  utimesSync(lock,prior,prior)
  build('APP_VERSION = "1.0.0"')
  for(const file of [pkg,lock])assert.equal(statSync(file).mtimeMs,prior.getTime())
})

test('非法值、重复赋值以及损坏的锁文件不会留下部分更新',t=>{
  const {pkg,lock,build}=checkout(t)
  const before=readFileSync(pkg,'utf8'),original=readFileSync(lock,'utf8')
  for(const bad of ['v2.0.0','2.0','01.0.0','1.0.0-rc..2','2.0.0-rc.01','../2.0.0']){
    assert.throws(()=>build(`APP_VERSION = "${bad}"`),/APP_VERSION/)
  }
  assert.throws(()=>build('APP_VERSION = "2.0.0" + suffix'),/APP_VERSION/)
  assert.throws(()=>build('APP_VERSION = "2.0.0"\nAPP_VERSION = "3.0.0"'),/APP_VERSION/)
  assert.equal(readFileSync(lock,'utf8'),original)
  for(const broken of ['{"version":"1.0.0","packages":{}}','{']){
    writeFileSync(lock,broken)
    assert.throws(()=>build('APP_VERSION = "2.0.0"'))
    assert.equal(readFileSync(lock,'utf8'),broken)
    assert.equal(readFileSync(pkg,'utf8'),before)
  }
})
