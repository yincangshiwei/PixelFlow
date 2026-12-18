import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHash,constants,generateKeyPairSync,sign} from 'node:crypto'
import {mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {dirname,join,sep} from 'node:path'
import {tmpdir} from 'node:os'
import {pathToFileURL} from 'node:url'
import {verifyInstallation} from '../main/release.mts'
import {checkIdentity} from '../scripts/identity.mjs'
import {readProduct} from '../scripts/branding.mjs'

const source=new URL('../../',import.meta.url)
const product=readProduct(source,'standard',new URL('editions.example.json',source))
const digest=data=>createHash('sha256').update(data).digest('hex')

function fixture(t){
  const dir=mkdtempSync(join(tmpdir(),'pf-origin-'))
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  return {dir,put(name,bytes){
    mkdirSync(dirname(join(dir,name)),{recursive:true})
    writeFileSync(join(dir,name),bytes)
  }}
}

test('标准版核对许可、名称、署名、主页和图标，允许 Git 换行符差异',t=>{
  const {dir,put}=fixture(t)
  const root=pathToFileURL(dir+sep)
  const license=readFileSync(new URL('LICENSE',source),'utf8').replaceAll('\r\n','\n')
  put('LICENSE',license.replaceAll('\n','\r\n'))
  put('resources/app.ico',readFileSync(new URL('resources/app.ico',source)))
  assert.equal(checkIdentity(root,product),license.trim())
  for(const field of ['NAME','TITLE','COPYRIGHT','COPYRIGHT_URL'])
    assert.throws(()=>checkIdentity(root,{...product,[field]:'other'}),/作者信息/)
  put('resources/app.ico','changed')
  assert.throws(()=>checkIdentity(root,product),/图标/)
  put('LICENSE','changed')
  assert.throws(()=>checkIdentity(root,product,'studio'),/协议/)
})

test('自建版可离线运行，替换许可文件会被拒绝',t=>{
  const {dir,put}=fixture(t)
  const trust={id:'',publicKey:'',files:{LICENSE:digest('ok')}}
  put('app/LICENSE','ok')
  verifyInstallation(dir,trust,product)
  put('app/LICENSE','changed')
  assert.throws(()=>verifyInstallation(dir,trust,product),/LICENSE/)
})

test('作者签名与具体发行编号绑定，拒绝删除证明、替换签名、篡改程序或清单',t=>{
  const {dir,put}=fixture(t)
  const {privateKey,publicKey}=generateKeyPairSync('rsa',{modulusLength:3072})
  const trust={id:'example',publicKey:publicKey.export({type:'spki',format:'pem'}),files:{LICENSE:digest('ok')}}
  const check=()=>verifyInstallation(join(dir,'resources'),trust,product)
  const files={}
  for(const name of ['PixelFlow.exe','resources/app/package.json','resources/app/LICENSE',
    'resources/app/dist/main.mjs','resources/engine/pixelflow-engine.exe']){
    put(name,'ok')
    files[name]=digest('ok')
  }
  function seal(override={}){
    const data=Buffer.from('PixelFlow-Release-v1\n'+JSON.stringify({kind:'application',
      releaseId:trust.id,product:product.NAME,version:product.VERSION,files,...override}))
    put('release.origin',data)
    put('release.origin.sig',sign('sha256',data,{key:privateKey,padding:constants.RSA_PKCS1_PSS_PADDING,saltLength:32}))
  }
  assert.throws(check,/release\.origin/)
  seal({releaseId:'other'})
  assert.throws(check,/发行编号/)
  seal({kind:'artifacts'})
  assert.throws(check,/不匹配/)
  seal({files:{}})
  assert.throws(check,/不完整/)
  seal()
  check()
  put('release.origin.sig',Buffer.alloc(384))
  assert.throws(check,/签名无效/)
  seal()
  put('release.origin','changed')
  assert.throws(check,/签名无效/)
  seal()
  for(const name of Object.keys(files)){
    put(name,'changed')
    assert.throws(check,/校验失败/)
    put(name,'ok')
  }
  rmSync(join(dir,'release.origin.sig'))
  assert.throws(check,/release\.origin\.sig/)
})
