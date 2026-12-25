import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, realpath, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { EngineClient } from '../main/engine-client.mts'
import { DiagnosticStore } from '../main/diagnostic-store.mts'
import { waitForPreviews } from '../preview-wait.mts'
import { defaults, features } from '../renderer/domain/catalog.ts'

const python = process.env.PF_PYTHON
test('真实引擎退出时记录退出码和脱敏的 stderr，正常关闭不产生崩溃记录', {timeout:30_000}, async t=>{
  const root=await realpath(await mkdtemp(join(tmpdir(),'PixelFlow 引擎日志-')))
  t.after(()=>rm(root,{recursive:true,force:true}))
  const store=new DiagnosticStore(root)
  const logs=store.status().directory
  const crash=join(logs,'crash.log')
  const normal=await EngineClient.connect(python,root,false,undefined,store)
  await normal.close()
  await assert.rejects(readFile(crash),{code:'ENOENT'})
  store.setVerbose(true)
  const client=await EngineClient.connect(python,root,false,undefined,store)
  try{
    // 按两个数据块注入同一行，避免操作系统合并写入导致测试失去覆盖。
    client.child.stderr.emit('data','marker token=PF_')
    client.child.stderr.emit('data','HIDDEN'+'\n'+'x'.repeat(33000)+'PF_HIDDEN\nlast marker')
  }finally{
    client.terminate()
    await client.ended
  }
  const text=await readFile(crash,'utf8')
  assert.match(text,/engine exitCode=/)
  for(const record of [text,client.problem,await readFile(join(logs,'desktop.log'),'utf8')]){
    assert.match(record,/marker token=\*+/)
    assert.match(record,/last marker/)
    assert.doesNotMatch(record,/PF_|HIDDEN/)
  }
})
test('切换环境等待旧预览结束，失联的预览不会阻塞后续操作', async()=>{
  const pending=new Set([new Promise(()=>{})])
  await assert.rejects(waitForPreviews(pending,10),/预览仍在计算/)
  pending.clear()
  await waitForPreviews(pending,10)
})
const pixel = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64')

test('主进程客户端通过真实 Python 管道导入、写出、重连回放', {timeout: 30_000}, async t => {
  assert.ok(python, '请将 PF_PYTHON 设为项目 Python 的绝对路径')
  // 和引擎一样使用实际目录名，Windows 的 TEMP 路径大小写可能与磁盘不同。
  const root = await realpath(await mkdtemp(join(tmpdir(), 'PixelFlow 服务-')))
  t.after(() => rm(root, {recursive: true, force: true}))
  const source = join(root, '素材.png')
  await writeFile(source, pixel)
  const dataDir = join(root, '隔离数据')
  const client = await EngineClient.connect(python, dataDir)
  try {
    const [catalog, imported] = await Promise.all([
      client.request('feature.list', {}),
      client.request('import.add', {paths: [source]}),
    ])
    assert.deepEqual(catalog.features.map(f => f.feature_id), features)
    assert.deepEqual(catalog.features[0].defaults, {...defaults().transparent_image, keep_matting: false})
    assert.equal(imported.entries[0].path, source)
    const entry = imported.entries[0].entry_id
    // 模拟独立看图窗口与工作台同时操作。后者不可在引擎仍持有预览锁时提交环境变更。
    const order=[]
    const viewing=client.request('preview.request',{
      feature_id:'basic_process',schema_version:1,entry_id:entry,
      source_version:imported.entries[0].source_version,revision:1,slot:'floating',
      purpose:'source',viewport:{max_size:4096},options:{},
    }).then(()=>order.push('image'))
    const saving=client.request('runtime.update',{patch:{device:'cpu'}}).then(()=>order.push('device'))
    await Promise.all([viewing,saving])
    assert.deepEqual(order,['image','device'])
    const args = {
      feature_id: 'transparent_image', schema_version: 1,
      entry_ids: [entry], options: {canvas_w: 32, canvas_h: 16},
      policy: {mode: 'copy'},
    }
    await assert.rejects(client.request('output.plan', {...args, extra: '未知'}), {code: 'invalid_request'})
    const plan = await client.request('output.plan', args)
    assert.equal(plan.targets[0].path, join(root, '素材_1.png'))
    const events = []
    const done = new Promise(resolve => {
      const unsubscribe = client.onJobEvent(event => {
        events.push(event)
        if (event.type === 'finished') {
          unsubscribe()
          resolve()
        }
      })
    })
    const job = await client.request('batch.start', {plan_id: plan.plan_id})
    await done
    assert.deepEqual(events.map(e => e.type), ['started', 'processing', 'succeeded', 'finished'])
    assert.ok(events.every(e => e.job_id === job.job_id && e.session_id === job.session_id))
    const image = await readFile(events[2].payload.path)
    assert.equal(image.readUInt32BE(16), 32)
    assert.equal(image.readUInt32BE(20), 16)
    assert.deepEqual(await readFile(source), pixel)
    await client.close()
    await assert.rejects(client.request('hello', {}), /已关闭/)
    const second = await EngineClient.connect(python, dataDir)
    try {
      const result = await second.request('job.replay', {job_id: job.job_id})
      assert.deepEqual(result.events, events)
    } finally {
      await second.close()
    }
  } finally {
    await client.close()
  }
})
