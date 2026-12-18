import {test} from 'node:test'
import assert from 'node:assert/strict'
import {join,resolve} from 'node:path'
import {mkdtempSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {applicationRoot} from '../main/storage.mts'

test('源码和本地 dist 复用项目根，外置免安装版跟随 exe',()=>{
  const root=resolve('..')
  assert.equal(applicationRoot('electron.exe',join(root,'desktop/dist')),root)
  assert.equal(applicationRoot(join(root,'dist/desktop/build/PixelFlow/PixelFlow.exe')),root)
  assert.equal(applicationRoot(join(root,'standalone/PixelFlow.exe')),join(root,'standalone'))
})
test('安装版的 runtime、models 位于版本槽之外，更新不改变资源根',t=>{
  const root=mkdtempSync(join(tmpdir(),'pf-install-'))
  t.after(()=>rmSync(root,{recursive:true}))
  const slot=join(root,'versions/0123456789abcdef')
  assert.equal(applicationRoot(join(slot,'PixelFlow.exe')),slot)
  writeFileSync(join(root,'.pixelflow-desktop-v1'),'PixelFlow Desktop')
  assert.equal(applicationRoot(join(slot,'PixelFlow.exe')),root)
})
