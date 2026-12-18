import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readProduct} from '../scripts/branding.mjs'
import {copyFileSync,existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join,sep} from 'node:path'
import {pathToFileURL} from 'node:url'

const root=new URL('../../',import.meta.url)
const samples=new URL('editions.example.json',root)

function checkout(t){
  const dir=mkdtempSync(join(tmpdir(),'pf-editions-'))
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  const base=pathToFileURL(dir+sep)
  for(const name of ['config.py','editions.example.json'])
    copyFileSync(new URL(name,root),new URL(name,base))
  return {base,local:new URL('editions.local.json',base)}
}

test('新检出目录构建标准版或企业版时自动从根目录示例初始化',t=>{
  for(const edition of ['standard','studio']){
    const {base,local}=checkout(t)
    assert.equal(existsSync(local),false)
    assert.deepEqual(readProduct(base,edition),readProduct(root,edition,samples))
    assert.deepEqual(readFileSync(local),readFileSync(samples))
  }
})

test('已有配置即使无法解析也不覆盖，标准版不依赖其内容',t=>{
  const {base,local}=checkout(t)
  const draft='{"private":"unfinished"'
  writeFileSync(local,draft)
  assert.equal(readProduct(base).NAME,readProduct(root,'standard',samples).NAME)
  assert.throws(()=>readProduct(base,'studio'),e=>e.message.includes('editions.local.json')&&!e.message.includes('unfinished'))
  assert.equal(readFileSync(local,'utf8'),draft)
})

test('指定外部配置时不创建或替换任何配置文件',t=>{
  const {base,local}=checkout(t)
  const external=new URL('external.json',base)
  readProduct(base,'standard',external)
  assert.throws(()=>readProduct(base,'studio',external),/PF_EDITIONS_FILE/)
  assert.equal(existsSync(external),false)
  copyFileSync(samples,external)
  assert.equal(readProduct(base,'print',external).NAME,'PrintFlow')
  assert.equal(existsSync(local),false)
})

test('公开版忽略本机私有配置，不同署名共享版本且只输出本次选定的五个字段',()=>{
  const standard=readProduct(root,'standard',new URL('nonexistent.json',root))
  const studio=readProduct(root,'studio',samples)
  const print=readProduct(root,'print',samples)
  assert.equal(standard.VERSION,studio.VERSION)
  assert.equal(standard.VERSION,print.VERSION)
  assert.deepEqual(Object.keys(standard).sort(),Object.keys(studio).sort())
  assert.equal(studio.TITLE,'StudioFlow - 图像处理工作台')
  assert.equal(print.TITLE,'PrintFlow - 印刷图像处理')
  assert.ok(!JSON.stringify(studio).includes('PrintFlow'))
  assert.throws(()=>readProduct(root,'missing',samples),/未配置/)
  assert.throws(()=>readProduct(root,'../outside',samples),/无效/)
})

test('拒绝私有字段、版本覆盖、无效名称与带凭据的链接，错误不打印配置值',t=>{
  const dir=mkdtempSync(join(tmpdir(),'pf-edition-'))
  t.after(()=>rmSync(dir,{recursive:true}))
  const target=join(dir,'test.json')
  for(const patch of [{APP_VERSION:'secret'}, {APP_NAME:'NUL'}, {APP_NAME:'../secret'},
     {APP_COPYRIGHT_URL:'http://example.com'},{APP_COPYRIGHT_URL:'https://secret@example.com'},{token:'secret'}]){
    writeFileSync(target,JSON.stringify({test:{APP_NAME:'Studio',APP_COPYRIGHT:'Studio',
      APP_COPYRIGHT_URL:'https://example.com',...patch}}))
    assert.throws(()=>readProduct(root,'test',target),e=>!e.message.includes('secret'))
  }
})
