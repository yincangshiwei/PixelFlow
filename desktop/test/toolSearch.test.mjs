import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {test} from 'node:test'
import {translate} from '../locale.mts'
import {batchSettings,searchTools,tools} from '../renderer/workspace/tools.ts'

const english=JSON.parse(readFileSync(new URL('../locales/en.json',import.meta.url),'utf8'))
const en=source=>translate(english,source)

test('工具搜索优先匹配当前译名、中文原名和快捷入口的参数组名称',()=>{
  for(const tool of [...tools,batchSettings]){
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
  assert.equal(searchTools('PDF转图片',en)[0].id,'pdf')
  const fr=source=>source==='图片压缩'?'Compression des images':source
  assert.equal(searchTools('compression des images',fr)[0].id,'compress')
  assert.equal(searchTools('图片压缩',fr)[0].id,'compress')
})
