import assert from 'node:assert/strict'
import {test} from 'node:test'
import {outputMode,planPolicy,policyDefaults} from '../renderer/domain/plan.ts'
import {workflowPaths} from '../main/permissions.mts'
import {createNode,parseFlow,validateFlow} from '../renderer/domain/workflow.ts'
import {packTemplate,unpackTemplate,outputFolder} from '../renderer/domain/workflowTemplate.ts'
import {comparisons} from '../renderer/fileTools/dedupe.ts'
import {searchTools} from '../renderer/workspace/tools.ts'

function fixture(){
  const source=createNode('source',0,0)
  const rename=createNode('rename',240,0)
  const flow={version:2,name:'按前缀分组编号',nodes:[source,rename],
    edges:[{from:source.id,to:rename.id,port:'result',input:'images'}]}
  return {flow,rename}
}

test('文件工具按清单编号打开实际功能',()=>{
  for(const [code,id] of Object.entries({B04:'check',B07:'info',A07:'archive',A01:'rename',A02:'dedupe'})){
    const tool=searchTools(code,s=>s)[0]
    assert.equal(tool.id,id)
    assert.ok(tool.fileTool&&!tool.task)
  }
})

test('重命名只接受独立副本，拒绝未知模板、表格列和原地操作',()=>{
  const {flow,rename}=fixture()
  assert.deepEqual(validateFlow(parseFlow(flow)),[])
  for(const params of [{match_column:101},{data_column:0},{in_place:true}]){
    const copy=structuredClone(flow)
    Object.assign(copy.nodes[1].params,params)
    assert.throws(()=>parseFlow(copy))
  }
  rename.params.template='{unknown}'
  assert.match(validateFlow(flow).join(),/未知字段/)
  rename.params.template='{excel}'
  rename.params.excel_file='C:/tests/code.csv'
  assert.match(validateFlow(flow).join(),/xlsx/)
  rename.params.template='{prefix}_{n}'
  rename.output.options.routing='replace'
  assert.match(validateFlow(flow).join(),/仅支持另存副本/)
  assert.throws(()=>parseFlow(flow),/仅支持另存副本/)
  rename.output.options.routing='local'
  rename.output.options.replace=true
  assert.throws(()=>parseFlow(flow),/仅支持另存副本/)
  rename.output.enabled=false
  assert.throws(()=>parseFlow(flow),/独立输出/)
})

test('只有表格命名需要读取工作簿，导入模板后改用新目录',()=>{
  const {flow,rename}=fixture()
  rename.params.excel_file='C:/private/sku.xlsx'
  assert.deepEqual(workflowPaths(flow).assets,[])
  rename.params.template='{excel}_{n}'
  assert.deepEqual(workflowPaths(flow).assets,['C:/private/sku.xlsx'])
  const template=packTemplate(flow,'商品','C:/desktop')
  assert.equal(template.folders.length,1)
  assert.match(template.folders[0],/重命名表/)
  assert.equal(outputFolder(template,0),false)
  assert.ok(!JSON.stringify(template).includes('C:/private'))
  const local=unpackTemplate(template,'D:/desktop',['D:/current'])
  assert.deepEqual(workflowPaths(local).assets,['D:\\current\\sku.xlsx'])
  assert.deepEqual(validateFlow(local),[])
})

test('查重时近似图的相同副本与实际对应图配对',()=>{
  const rows=[{entry_id:'a',group:1},{entry_id:'b',group:1,peer:'a'},
    {entry_id:'c',group:1,peer:'b'},{entry_id:'d',group:0}]
  const [group]=comparisons(rows)
  assert.equal(group.members.length,3)
  assert.deepEqual(group.pairs,[[rows[0],rows[1]],[rows[1],rows[2]]])
})

test('文件输出沿用公共选项，隐藏的覆盖和源目录偏好不改写工作台',()=>{
  const p={...policyDefaults(),mode:'custom',desktop:'C:/Desktop',custom:'D:/out',replace:true}
  const original=structuredClone(p)
  const report={mode:'custom',root_dir:p.custom,auto_subfolder:true,keep_structure:false,file_overwrite:false}
  assert.deepEqual(planPolicy(p,'info'),report)
  for(const tool of ['archive','rename'])assert.deepEqual(planPolicy(p,tool),{...report,keep_structure:true})
  assert.deepEqual(p,original)
  assert.equal(planPolicy(p).file_overwrite,true)
  for(const mode of ['copy','overwrite']){
    p.mode=mode
    assert.equal(outputMode(p,'info'),'desktop')
    assert.equal(planPolicy(p,'info').root_dir,p.desktop)
    for(const tool of ['archive','rename']){
      const settings=planPolicy(p,tool)
      assert.equal(settings.mode,'copy')
      assert.ok(!settings.root_dir&&!settings.file_overwrite)
    }
    assert.equal(planPolicy(p).mode,mode)
  }
  p.mode='custom'
  p.custom=''
  assert.equal(outputMode(p,'info'),'custom')
  assert.equal(planPolicy(p,'info').root_dir,'')
})

test('旧前缀字段只在载入时升级，两项新参数有默认值，普通文本和模板原件不变',()=>{
  const {flow,rename}=fixture()
  const p=rename.params
  delete p.prefix_separator
  delete p.prefix_part
  Object.assign(p,{template:'sku_{sku}_{n}_{sku}',group:'sku',insert:'保留{sku}'})
  const original=structuredClone(flow)
  const migrated=parseFlow(flow)
  assert.deepEqual(flow,original)
  assert.deepEqual(migrated.nodes[1].params,{...p,template:'sku_{prefix}_{n}_{prefix}',group:'prefix',
    prefix_separator:'',prefix_part:1})
  assert.deepEqual(validateFlow(migrated),[])
  const stored=packTemplate(flow,'照片','C:/desktop')
  assert.deepEqual(unpackTemplate(stored,'D:/desktop',[]),migrated)
  p.template='{sku}'.repeat(100)
  assert.equal(parseFlow(flow).nodes[1].params.template,'{prefix}'.repeat(100))
  delete p.digits
  assert.throws(()=>parseFlow(flow))
})

test('按前缀分组编号支持自定义分隔符和提取位置，拒绝非法参数',()=>{
  const {flow,rename}=fixture()
  const p=rename.params
  Object.assign(p,{template:'{prefix}_{n}',group:'prefix',prefix_separator:'--',prefix_part:2})
  assert.deepEqual(parseFlow(flow),flow)
  assert.deepEqual(validateFlow(flow),[])
  for(const prefix_separator of [' ','.','-','💠'.repeat(32)]){
    p.prefix_separator=prefix_separator
    assert.equal(parseFlow(flow).nodes[1].params.prefix_separator,prefix_separator)
  }
  for(const patch of [{prefix_part:0},{prefix_part:256},{prefix_part:1.5},{prefix_part:null},
      {prefix_separator:'\\'},{prefix_separator:'/'},{prefix_separator:'\n'},{prefix_separator:'💠'.repeat(33)},
      {prefix_separator:null},{group:'other'}]){
    const bad=structuredClone(flow)
    Object.assign(bad.nodes[1].params,patch)
    assert.throws(()=>parseFlow(bad))
  }
  for(const query of ['按前缀分组编号','分隔符'])assert.equal(searchTools(query,s=>s)[0].id,'rename')
})
