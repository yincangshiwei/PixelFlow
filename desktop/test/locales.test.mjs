import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,mkdirSync,readFileSync,rmSync,writeFileSync,symlinkSync} from 'node:fs'
import fs from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join,dirname} from 'node:path'
import {chooseLocale,placeholders,translate,validatePack} from '../locale.mts'
import {builtins,readLanguages} from '../main/locales.mts'

const pack=(messages={},patch={})=>({schemaVersion:1,locale:'fr',name:'Français',messages,...patch})
function directory(t){
  const root=mkdtempSync(join(tmpdir(),'pf-locales-'))
  t.after(()=>rmSync(root,{recursive:true,force:true}))
  return root
}
function put(root,name,value){
  writeFileSync(join(root,name),typeof value==='string'?value:JSON.stringify(value),'utf8')
}
const byCode=(catalog,code)=>catalog.packs.find(p=>p.locale===code)

test('内置中英文消息键完整一致，全部语言包和占位符符合公开标准',()=>{
  assert.deepEqual(builtins.map(p=>p.locale),['zh-CN','en'])
  const [chinese,english]=builtins
  for(const builtin of builtins)validatePack(builtin,builtin.locale+'.json')
  const keys=new Set(Object.keys(chinese.messages))
  assert.deepEqual(Object.keys(english.messages).filter(key=>!keys.has(key)),[],'英文不得存在没有中文模板的键')
  assert.deepEqual([...keys].filter(key=>!Object.hasOwn(english.messages,key)),[],'英文必须覆盖全部中文模板键')
  for(const key of keys){
    assert.equal(placeholders(english.messages[key]),placeholders(key),key)
  }
})

test('首次按系统语言匹配，未匹配默认中文；手动选择优先且丢失时回退中文',()=>{
  const codes=['zh-CN','en','fr','pt-BR']
  for(const [system,expected] of [
    ['zh-CN','zh-CN'],['zh-TW','zh-CN'],['ZH_cn','zh-CN'],['en-US','en'],
    ['fr_CA','fr'],['pt-PT','pt-BR'],['de-DE','zh-CN'],['','zh-CN']
  ])assert.equal(chooseLocale(codes,undefined,system),expected,system)
  assert.equal(chooseLocale([...codes,'pt-PT'],undefined,'pt-PT'),'pt-PT')
  assert.equal(chooseLocale(codes,'en','zh-CN'),'en')
  assert.equal(chooseLocale(codes,'fr','en-US'),'fr')
  assert.equal(chooseLocale(codes,'de','en-US'),'zh-CN')
})

test('语言包标准保留原生名称和字符串，允许稀疏翻译、重排占位符及 UTF-8 内容',()=>{
  const input=pack({'共 {0} 张，成功 {1} 张':'{1} réussies sur {0}',保存:'Enregistrer'}, {name:' Français '})
  const result=validatePack(input,'fr.json')
  assert.equal(result.name,'Français')
  assert.equal(result.locale,'fr')
  assert.equal(result.messages.保存,'Enregistrer')
  assert.equal(Object.getPrototypeOf(result.messages),null)
  assert.deepEqual(input.name,' Français ')
  assert.equal(validatePack(pack(),'fr.json').locale,'fr')
  assert.equal(validatePack(pack({}, {locale:'pt-BR'}),'pt-BR.json').locale,'pt-BR')
})

test('拒绝不兼容协议、非法或不对应文件名的语言代码、无效名称和字典',()=>{
  const invalid=[
    null,[],{...pack(),schemaVersion:2},{...pack(),schemaVersion:'1'},
    pack({}, {locale:'../fr'}),pack({}, {locale:'en_US'}),pack({}, {locale:'FR'}),
    pack({}, {locale:''}),pack({}, {locale:42}),
    pack({}, {name:''}),pack({}, {name:'  '}),pack({}, {name:'x'.repeat(81)}),
    pack({}, {name:'Français\n'}),pack({}, {name:42}),
    pack([]),pack(null),pack('Enregistrer'),pack({保存:42}),pack({保存:null}),
    pack({保存:''}),pack({保存:'  '}),pack({'':'Save'}),
    pack(JSON.parse('{"__proto__":"unsafe"}')),pack({constructor:'unsafe'}),pack({prototype:'unsafe'})
  ]
  for(const value of invalid)assert.throws(()=>validatePack(value,'fr.json'))
  assert.throws(()=>validatePack(pack(),'de.json'),/filename/)
  assert.throws(()=>validatePack(pack(),'FR.json'),/filename/)
})

test('占位符缺失或新增时拒绝整个语言包，避免运行时丢失数量和路径',()=>{
  for(const [source,value] of [
    ['共 {0} 张','Total'],['共 {0} 张','Total {1}'],['保存','Save {0}'],
    ['{0} / {1}','{0}'],['{0} / {1}','{0} / {1} / {2}']
  ])assert.throws(()=>validatePack(pack({[source]:value}),'fr.json'),/placeholders/)
})

test('呈现时插入参数，未知消息回退原文；原型名称和替换字符串不会被当代码执行',()=>{
  const language=pack({'成功 {0}，总计 {1}':'{0} of {1} succeeded','名称 {0}':'Name {0}'})
  assert.equal(translate(language,'成功 {0}，总计 {1}',[2,3]),'2 of 3 succeeded')
  assert.equal(translate(language,'名称 {0}',['$& <img src=x onerror=alert(1)>']),
    'Name $& <img src=x onerror=alert(1)>')
  assert.equal(translate(language,'没有翻译'),'没有翻译')
  assert.equal(translate(undefined,'第 {0} 项',[4]),'第 4 项')
  assert.equal(translate(language,'成功 {0}，总计 {1}',[2]),'2 of {1} succeeded')
  assert.equal(translate(language,null),'')
  assert.equal(translate(language,0),'0')
  assert.equal(translate(language,'constructor'),'constructor')
  assert.equal(translate(language,'toString'),'toString')
  assert.equal(translate(language,'__proto__'),'__proto__')
  const contextual=pack({'关闭':'Close','关闭 [switch]':'Off'})
  assert.equal(translate(contextual,'关闭'),'Close')
  assert.equal(translate(contextual,'关闭',[],'switch'),'Off')
  assert.equal(translate(contextual,'关闭',[],'missing'),'Close')
})

test('首次创建可编辑中英模板，重新读取不覆盖用户修改，并支持 UTF-8 BOM',async t=>{
  const root=join(directory(t),'new','locales')
  const first=await readLanguages(root,'en-US')
  assert.deepEqual(first.packs.map(p=>p.locale),['zh-CN','en'])
  assert.deepEqual(first.problems,[])
  assert.equal(first.systemLocale,'en-US')
  assert.equal(first.directory,root)
  for(const builtin of builtins){
    assert.deepEqual(JSON.parse(readFileSync(join(root,builtin.locale+'.json'),'utf8')),builtin)
  }
  const override='\uFEFF'+JSON.stringify(pack({保存:'Custom save'}, {locale:'en',name:'My English'}))
  put(root,'en.json',override)
  const second=await readLanguages(root,'zh-CN')
  assert.equal(readFileSync(join(root,'en.json'),'utf8'),override)
  assert.equal(byCode(second,'en').name,'My English')
  assert.equal(translate(byCode(second,'en'),'保存'),'Custom save')
  assert.deepEqual(second.problems,[])
  const untouched=Object.keys(builtins[1].messages).find(key=>key!=='保存')
  if(untouched)assert.equal(byCode(second,'en').messages[untouched],builtins[1].messages[untouched])
})

test('重新加载发现新增语言，缺项回退中文原文，移除后不再提供该语言',async t=>{
  const root=directory(t)
  await readLanguages(root,'fr-FR')
  put(root,'fr.json',pack({保存:'Enregistrer'}))
  const added=await readLanguages(root,'fr-FR')
  assert.equal(byCode(added,'fr').name,'Français')
  assert.equal(chooseLocale(added.packs.map(p=>p.locale),undefined,added.systemLocale),'fr')
  assert.equal(translate(byCode(added,'fr'),'保存'),'Enregistrer')
  assert.equal(translate(byCode(added,'fr'),'缺少的条目'),'缺少的条目')
  rmSync(join(root,'fr.json'))
  const removed=await readLanguages(root,'fr-FR')
  assert.equal(byCode(removed,'fr'),undefined)
  assert.equal(chooseLocale(removed.packs.map(p=>p.locale),'fr',removed.systemLocale),'zh-CN')
})

test('损坏的覆盖与新增语言分别报告，其他语言仍能加载，坏文件原样保留',async t=>{
  const root=directory(t)
  const broken='{ unfinished JSON'
  put(root,'en.json',broken)
  put(root,'fr.json',pack({保存:'Enregistrer'}))
  put(root,'de.json',pack({}, {locale:'de',name:'Deutsch',schemaVersion:99}))
  put(root,'fr-extra.json',pack({保存:'Wrong filename'}))
  put(root,'readme.txt','Ignored non-language file')
  const result=await readLanguages(root,'de-DE')
  assert.equal(readFileSync(join(root,'en.json'),'utf8'),broken)
  assert.deepEqual(byCode(result,'en'),builtins[1])
  assert.equal(translate(byCode(result,'fr'),'保存'),'Enregistrer')
  assert.equal(byCode(result,'de'),undefined)
  assert.equal(result.problems.length,3)
  for(const name of ['en.json','de.json','fr-extra.json'])assert.ok(result.problems.some(p=>p.startsWith(name+':')))
})

test('拒绝字符串中损坏的 UTF-8 字节，不向界面传递替代字符或丢弃其他语言包',async t=>{
  const root=directory(t)
  const invalid=Buffer.from(JSON.stringify(pack({保存:'Invalid'}, {locale:'en',name:'English'})))
  invalid[invalid.indexOf('Invalid')]=0xff
  writeFileSync(join(root,'en.json'),invalid)
  put(root,'fr.json',pack({保存:'Enregistrer'}))
  const result=await readLanguages(root,'en-US')
  assert.equal(result.problems.length,1)
  assert.match(result.problems[0],/^en\.json:/)
  assert.deepEqual(byCode(result,'en'),builtins[1])
  assert.equal(translate(byCode(result,'fr'),'保存'),'Enregistrer')
  assert.deepEqual(readFileSync(join(root,'en.json')),invalid)
})

test('创建模板失败时仍扫描可读取的语言目录，并分别报告失败文件',async t=>{
  const root=directory(t)
  put(root,'fr.json',pack({保存:'Enregistrer'}))
  t.mock.method(fs,'writeFile',async()=>{throw Object.assign(Error('access denied'),{code:'EACCES'})})
  const result=await readLanguages(root,'fr-FR')
  assert.equal(translate(byCode(result,'fr'),'保存'),'Enregistrer')
  assert.deepEqual(result.packs.map(p=>p.locale),['zh-CN','en','fr'])
  assert.deepEqual(result.problems,['zh-CN.json: access denied','en.json: access denied'])
})

test('非普通文件和超大语言包被跳过，目录初始化失败仍返回内置语言',async t=>{
  const root=directory(t)
  mkdirSync(join(root,'fr.json'))
  put(root,'de.json',' '.repeat(2*1024*1024+1))
  const result=await readLanguages(root,'en-US')
  assert.equal(result.packs.length,2)
  assert.equal(result.problems.length,2)
  assert.ok(result.problems.every(p=>p.includes('regular JSON file')))
  const file=join(root,'not-a-directory')
  writeFileSync(file,'unchanged')
  const blocked=await readLanguages(file,'fr-FR')
  assert.deepEqual(blocked.packs,builtins)
  assert.equal(blocked.problems.length,1)
  assert.equal(readFileSync(file,'utf8'),'unchanged')
})

test('语言目录内的符号链接不会读取目录外的语言包',async t=>{
  const root=directory(t)
  const localeDir=join(root,'locales')
  mkdirSync(localeDir)
  const outside=join(root,'outside.json')
  put(dirname(outside),'outside.json',pack({保存:'External content'}))
  try{symlinkSync(outside,join(localeDir,'fr.json'),'file')}
  catch(error){
    if(['EPERM','EACCES','ENOTSUP'].includes(error.code)){t.skip('此 Windows 账号不能创建文件符号链接');return}
    throw error
  }
  const result=await readLanguages(localeDir,'fr-FR')
  assert.equal(byCode(result,'fr'),undefined)
  assert.ok(result.problems.some(p=>p.startsWith('fr.json:')))
  assert.equal(JSON.parse(readFileSync(outside,'utf8')).messages.保存,'External content')
})
