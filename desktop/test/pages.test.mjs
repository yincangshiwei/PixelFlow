import {test} from 'node:test'
import assert from 'node:assert/strict'
import {resolve} from 'node:path'
import {readImport,readPlan,readSnapshot} from '../main/pages.mts'
import {externalFiles,workflowPaths} from '../main/permissions.mts'

test('宿主拼合导入结果，保留末页的跳过项和需确认的引用',async()=>{
  const collection={id:'c',count:2}
  const engine={async request(method,params){
    if(method==='import.add'){
      assert.ok(params.page_size>0)
      return {collection,entries:[1],skipped:[],references:[],cursor:'next'}
    }
    assert.equal(method,'import.page')
    assert.equal(params.cursor,'next')
    return {collection,entries:[2],skipped:['invalid'],references:[{id:'ref'}]}
  }}
  assert.deepEqual(await readImport(engine,{paths:['folder']}),{
    collection,entries:[1,2],skipped:['invalid'],references:[{id:'ref'}],
  })
})

test('宿主合并清单并阻止跨批次或覆盖确认不一致的分页',async()=>{
  const base={plan_id:'plan',confirm_required:true}
  const client=extra=>({async request(method,params){
    if(method==='output.plan')return {...base,targets:[1],cursor:'next'}
    assert.equal(method,'output.page')
    assert.equal(params.cursor,'next')
    return {...base,targets:[2],...extra}
  }})
  assert.deepEqual(await readPlan(client(),{}),{...base,targets:[1,2]})
  for(const extra of [{plan_id:'old'},{confirm_required:false},{cursor:'next'},{targets:[]}]){
    await assert.rejects(readPlan(client(extra),{}),/计划已变更/)
  }
})

test('宿主按引擎返回的偏移读取快照，旧轮次和缺页不产生半份结果',async()=>{
  const job={session_id:'s',job_id:'j'}
  const meta={plan_id:'plan',confirm_required:true,options:{},policy:{mode:'overwrite'}}
  const client=extra=>({async request(method,params){
    assert.equal(method,'session.snapshot')
    assert.equal(params.session_id,job.session_id)
    assert.equal(params.job_id,job.job_id)
    if(!params.offset)return {...meta,targets:['a'],states:{a:'success'},next_offset:1}
    assert.equal(params.offset,1)
    return {...meta,targets:['b'],states:{b:'pending'},...extra}
  }})
  assert.deepEqual(await readSnapshot(client(),job),{
    ...meta,targets:['a','b'],states:{a:'success',b:'pending'},
  })
  await assert.rejects(readSnapshot(client({plan_id:'old'}),job),/快照已变化/)
  await assert.rejects(readSnapshot(client({next_offset:4}),job),/不连续/)
})

test('仅在使用 Excel 排序、表格文字或元数据时申请文件读取权限',()=>{
  const table=resolve('sort.xlsx'),sheet=resolve('labels.xlsx'),asset=resolve('logo.png')
  const options={sort_mode:'default',excel_path:table,overlay_layers:[
    {type:'text',source:'filename',excelFile:sheet},
    {type:'image',asset,excelFile:sheet},
  ]}
  const flow={nodes:[{kind:'img2doc',output:{enabled:false},params:options}],edges:[]}
  assert.deepEqual(externalFiles(options),[asset])
  assert.deepEqual(workflowPaths(flow).assets,[asset])
  options.sort_mode='excel_sort'
  options.overlay_layers[0].source='excel'
  assert.deepEqual(externalFiles(options),[table,sheet,asset])
  options.sort_mode='folder_filename'
  options.overlay_layers[0].visible=false
  assert.deepEqual(workflowPaths(flow).assets,[asset])
  const fields={title:{enabled:true,source:'excel',excel_file:sheet}}
  assert.deepEqual(externalFiles({fields,clear_all:true}),[])
  assert.deepEqual(externalFiles({fields,clear_all:false}),[sheet])
  fields.title.source='fixed'
  assert.deepEqual(externalFiles({fields}),[])
})
