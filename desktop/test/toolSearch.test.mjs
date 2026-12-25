import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {test} from 'node:test'
import {translate} from '../locale.mts'
import {firstPage,workspaceLinks,searchTools,toolDirectory,tools,recentTools} from '../renderer/workspace/tools.ts'
import {flatten,readFavorites} from '../renderer/domain/favorites.ts'

const english=JSON.parse(readFileSync(new URL('../locales/en.json',import.meta.url),'utf8'))
const en=source=>translate(english,source)

test('启动页采用组内首个页面，支持快捷项和只读页面，跳过导入命令及无效项目',()=>{
  const {pages}=toolDirectory(false,false)
  const order=flatten(readFavorites([
    {id:'folder-1',name:'空组',tools:[]},'extract',
    {id:'folder-2',name:'检查',tools:['invalid','metadata_edit','dpi']},'upscale'
  ],Object.keys(pages),[]))
  assert.deepEqual(firstPage(order),{feature:'metadata_edit',shortcut:'',preview:''})
  assert.deepEqual(firstPage(['trim','upscale']),{feature:'transparent_image',shortcut:'trim',preview:''})
  assert.deepEqual(firstPage(['compressPlus']),{feature:'basic_process',shortcut:'compressPlus',preview:''})
  assert.equal(firstPage(['dedupe','basic_process']).preview,'dedupe')
  for(const ids of [[],['extract'],['invalid','workflow','toString']]){
    assert.deepEqual(firstPage(ids),{feature:'basic_process',shortcut:'',preview:''})
  }
})

test('单图按当前模式的可用顺序选择首项，跳过批量专用项和文档抽图',()=>{
  const order=['img2doc','sequence','extract','phone','image_overlay','transparent_image']
  assert.equal(firstPage(order).feature,'img2doc')
  for(const editing of [false,true]){
    const scope=toolDirectory(true,editing)
    assert.equal(firstPage(order,scope).feature,'image_overlay')
    assert.equal(firstPage(['sequence','dpi','upscale'],scope).shortcut,'dpi')
    assert.equal(firstPage(['img2doc','extract'],scope).feature,'basic_process')
  }
})

test('单图目录只提供可用工具，文档抽图只出现在素材总览，搜索不会找回批量入口',()=>{
  const batch=toolDirectory(false,false)
  const browse=toolDirectory(true,false)
  const edit=toolDirectory(true,true)
  assert.deepEqual(batch.items,tools.filter(t=>!t.target))
  assert.deepEqual(edit.items.map(t=>t.id),['basic_process','metadata_edit','transparent_image','image_overlay','upscale'])
  assert.deepEqual(browse.items,[...edit.items,batch.pages.extract])
  for(const scope of [browse,edit]){
    for(const text of ['批量','batch','批量编号','sequence','排版导出','img2doc','工作流','workflow','编号','A01','待开发','batchAcceleration']){
      assert.deepEqual(searchTools(text,en,scope),[],text)
    }
    for(const item of Object.values(scope.pages)){
      assert.equal(searchTools(en(item.name),en,scope)[0]?.id,item.id)
      assert.equal(scope.pages[item.id],item)
    }
    assert.equal(searchTools('文件夹',en,scope)[0]?.id,'folderView')
    for(const query of ['文件夹快捷方式','图片快捷方式','folder shortcut','.lnk']){
      assert.equal(searchTools(query,en,scope)[0]?.id,'folderView')
    }
    assert.equal(searchTools('修改 DPI',en,scope)[0]?.id,'dpi')
    assert.equal(searchTools('方向键 微调',en,scope)[0]?.id,'image_overlay')
    assert.equal(searchTools('layer nudge',en,scope)[0]?.id,'image_overlay')
    assert.equal(searchTools('主体 九宫格',en,scope)[0]?.id,'transparent_image')
    assert.equal(searchTools('大图放大 内存估算',en,scope)[0]?.id,'upscale')
    assert.equal(searchTools('ImageSR VRAM',en,scope)[0]?.id,'upscale')
  }
  assert.equal(searchTools('文档抽图',en,browse)[0].id,'extract')
  assert.deepEqual(searchTools('文档抽图',en,edit),[])
  assert.equal(searchTools('批量编号',en,batch)[0].id,'sequence')
  assert.match(batch.pages.basic_process.description,/编号/)
})

test('工具箱和分类仅统计独立工具，已有快捷项仍能从搜索、收藏和分组打开',()=>{
  const batch=toolDirectory(false,false)
  assert.equal(batch.items.length,38)
  assert.equal(batch.items.filter(t=>!t.layout).length,13)
  assert.deepEqual(batch.items.filter(t=>t.group==='基础处理').map(t=>t.id),['basic_process','phone','enhance'])
  const aliases=tools.filter(t=>t.target)
  assert.equal(aliases.length,10)
  for(const alias of aliases){
    assert.ok(batch.items.includes(batch.pages[alias.feature]))
    assert.equal(batch.pages[alias.id],alias)
    assert.equal(searchTools(alias.name,en,batch)[0],alias)
    assert.ok(!batch.items.includes(alias))
  }
})

test('最近使用按主工具保留最近一次的次序，先过滤当前模式不支持的旧快捷项',()=>{
  const legacy=['bad','workflow','sequence','trim','matting','extract','format','dpi','transparent_image','basic_process']
  assert.deepEqual(recentTools(legacy),['workflow','basic_process','transparent_image','extract'])
  assert.deepEqual(recentTools(legacy,toolDirectory(true,false)),['transparent_image','extract','basic_process'])
  assert.deepEqual(recentTools(legacy,toolDirectory(true,true)),['transparent_image','basic_process'])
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

test('蒙版保护、弱边框和放大透明通道定位已有工具',()=>{
  for(const [query,id] of [['蒙版保护','matting'],['弱边框','trim'],['贴边发丝','trim'],['透明保护','upscale'],
    ['faint border','trim'],['transparency protection','upscale']])
    assert.equal(searchTools(query,en)[0]?.id,id,query)
})

test('本地模型搜索涵盖抠图和高清放大，量化模型定位至 ImageSR',()=>{
  for(const query of ['本地模型','local model','连续推理','repeated inference']){
    const matches=searchTools(query,en).map(tool=>tool.id)
    assert.ok(matches.includes('matting')&&matches.includes('upscale'),query)
  }
  assert.equal(searchTools('W4A8',en)[0]?.id,'upscale')
})

test('加载和释放抠图模型的关键词定位 AI 抠图',()=>{
  for(const query of ['加载模型','释放模型','load model','release model','BEN3 CUDA','CPU 抠图超时','BEN3 timeout'])
    assert.equal(searchTools(query,en)[0]?.id,'matting',query)
})

test('工具搜索保留编号、多关键词、无空格和自定义语言包匹配',()=>{
  assert.deepEqual(searchTools('a03',en).map(tool=>tool.id),['crop','resize'])
  assert.equal(searchTools('智能抠图增强 主体定位',en)[0].id,'matting')
  assert.equal(searchTools('智能增强 默认开启',en)[0].id,'matting')
  assert.equal(searchTools('smart cutout enhancement',en)[0].id,'matting')
  assert.equal(searchTools('原名另存',en)[0].id,'singleMode')
  for(const keyword of ['批量操作','清空工作区','刷新预览','清空预览','移除所选预览','恢复全部预览','处理日志','完成提醒','clear workspace'])
    assert.equal(searchTools(keyword,en)[0].id,'batchMode')
  // “processing” 和 “log” 也可以分别命中批量处理报告的名称和关键词。
  assert.ok(searchTools('processing log',en).some(tool=>tool.id==='batchMode'))
  assert.equal(searchTools('PDF转图片',en)[0].id,'pdf')
  const fr=source=>source==='图片压缩'?'Compression des images':source
  assert.equal(searchTools('compression des images',fr)[0].id,'compress')
  assert.equal(searchTools('图片压缩',fr)[0].id,'compress')
})

test('硬件信息定位到状态栏，在单图和批量模式中均可使用',()=>{
  for(const scope of [toolDirectory(false,false),toolDirectory(true,false),toolDirectory(true,true)]){
    for(const query of ['设备信息','CPU 线程','显卡驱动','硬件配置','device info','GPU driver']){
      assert.equal(searchTools(query,en,scope)[0]?.id,'deviceInfo',query)
    }
    assert.equal(scope.pages.deviceInfo,undefined)
  }
})

test('诊断与日志在单图和批量模式下均能从工具搜索定位，不计入处理工具',()=>{
  for(const scope of [toolDirectory(false,false),toolDirectory(true,false),toolDirectory(true,true)]){
    const link=scope.links.find(t=>t.id==='diagnosticSettings')
    assert.ok(link)
    assert.equal(scope.pages[link.id],undefined)
    for(const query of ['后台日志','诊断与日志','详细调试','导出诊断包','debug logs','stack trace','verbose']){
      assert.equal(searchTools(query,en,scope)[0],link,query)
    }
  }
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
