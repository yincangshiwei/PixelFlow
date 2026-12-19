import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {test} from 'node:test'
import {translate} from '../locale.mts'
import {workspaceLinks,searchTools,toolDirectory,tools} from '../renderer/workspace/tools.ts'

const english=JSON.parse(readFileSync(new URL('../locales/en.json',import.meta.url),'utf8'))
const en=source=>translate(english,source)

test('单图目录只提供可用工具，文档抽图只出现在素材总览，搜索不会找回批量入口',()=>{
  const batch=toolDirectory(false,false)
  const browse=toolDirectory(true,false)
  const edit=toolDirectory(true,true)
  assert.deepEqual(batch.items,tools)
  assert.deepEqual(edit.items.map(t=>t.id),['basic_process','format','compress','dpi','metadata_edit',
    'transparent_image','image_overlay','matting','trim','upscale'])
  assert.deepEqual(browse.items,[...edit.items,batch.pages.extract])
  for(const scope of [browse,edit]){
    for(const text of ['批量','batch','批量编号','sequence','排版导出','img2doc','工作流','workflow','编号','A01','待开发','batchAcceleration']){
      assert.deepEqual(searchTools(text,en,scope),[],text)
    }
    for(const item of scope.items){
      assert.equal(searchTools(en(item.name),en,scope)[0]?.id,item.id)
      assert.equal(scope.pages[item.id],item)
    }
    assert.equal(searchTools('文件夹',en,scope)[0]?.id,'folderView')
    assert.equal(searchTools('修改 DPI',en,scope)[0]?.id,'dpi')
    assert.equal(searchTools('方向键 微调',en,scope)[0]?.id,'image_overlay')
    assert.equal(searchTools('layer nudge',en,scope)[0]?.id,'image_overlay')
    assert.equal(searchTools('主体 九宫格',en,scope)[0]?.id,'transparent_image')
  }
  assert.equal(searchTools('文档抽图',en,browse)[0].id,'extract')
  assert.deepEqual(searchTools('文档抽图',en,edit),[])
  assert.equal(searchTools('批量编号',en,batch)[0].id,'sequence')
  assert.match(batch.pages.basic_process.description,/编号/)
})

test('工具搜索优先匹配当前译名、中文原名和快捷入口的参数组名称',()=>{
  for(const tool of [...tools,...workspaceLinks]){
    for(const label of new Set([tool.name,tool.target].filter(Boolean))){
      for(const query of [label,en(label)])assert.equal(searchTools(query,en)[0]?.id,tool.id,query)
    }
  }
  assert.equal(searchTools('  TRIM   transparent EDGES ',en)[0].id,'trim')
  assert.equal(searchTools('PDF to images',en)[0].id,'pdf')
  assert.equal(searchTools('Batch rename',en)[0].id,'sequence')
})

test('工具搜索保留编号、多关键词、无空格和自定义语言包匹配',()=>{
  assert.deepEqual(searchTools('a03',en).map(tool=>tool.id),['crop','resize'])
  assert.equal(searchTools('智能抠图增强 主体定位',en)[0].id,'matting')
  assert.equal(searchTools('原名另存',en)[0].id,'singleMode')
  assert.equal(searchTools('PDF转图片',en)[0].id,'pdf')
  const fr=source=>source==='图片压缩'?'Compression des images':source
  assert.equal(searchTools('compression des images',fr)[0].id,'compress')
  assert.equal(searchTools('图片压缩',fr)[0].id,'compress')
})

test('D06 仅跳转至 AI Agent 设置，不加入工具、常用项或工作流节点',()=>{
  const batch=toolDirectory(false,false)
  const link=batch.links.find(t=>t.id==='agentSettings')
  assert.ok(link)
  assert.equal(link.feature,undefined)
  assert.equal(link.task,undefined)
  assert.equal(batch.pages[link.id],undefined)
  for(const query of ['D06','AI Agent','MCP 安装','CLI','HTTP API','Skill 更新','固定入口','版本检查','Skill version']){
    assert.equal(searchTools(query,en,batch)[0],link,query)
  }
})
