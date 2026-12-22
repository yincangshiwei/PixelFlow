import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readdirSync,readFileSync} from 'node:fs'
import {resolve} from 'node:path'
import ts from 'typescript'
import {parse as parseSfc} from '@vue/compiler-sfc'
import {parse as parseTemplate} from '@vue/compiler-dom'

test('界面使用定制弹窗，翻译调用与可见中文均登记在语言包中，英文无遗漏中文',()=>{
 const root=resolve(import.meta.dirname,'..')
 const chinese=JSON.parse(readFileSync(resolve(root,'locales/zh-CN.json'),'utf8')).messages
 const english=JSON.parse(readFileSync(resolve(root,'locales/en.json'),'utf8')).messages
 const han=/\p{Script=Han}/u
 const failures=[]
 function check(source,file){
  const ast=ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true)
  function walk(node){
   if(ts.isCallExpression(node)||ts.isNewExpression(node)){
    const method=node.expression.getText(ast)
    if(file.startsWith('renderer/')&&/^(?:(?:window|globalThis)\.)?(?:confirm|prompt|alert)$/.test(method))
      failures.push(file+': use the workspace dialog instead of '+method)
    if(file.startsWith('main/')&&!file.endsWith('confirm.mts')&&/^dialog\.showMessageBox(?:Sync)?$/.test(method))
      failures.push(file+': use ask or showMessage for workspace dialogs')
    const translated=['t','$t','translate'].includes(method)
    // Release verification can fail before the language catalog is available.
    const diagnostic=method==='Error'&&file!=='main/release.mts'
    const key=(translated||diagnostic)&&node.arguments?.[0]
    if(key&&ts.isStringLiteral(key)&&han.test(key.text)&&!Object.hasOwn(chinese,key.text))
     failures.push(file+': missing message '+key.text)
   }
   ts.forEachChild(node,walk)
  }
  walk(ast)
 }
 for(const file of ['engine-text.mts','history-text.mts'])check(readFileSync(resolve(root,file),'utf8'),file)
 for(const dir of ['renderer','main','preload'])for(const file of readdirSync(resolve(root,dir),{recursive:true}).filter(f=>/\.(?:vue|ts|mts)$/.test(f))){
  const name=dir+'/'+file,source=readFileSync(resolve(root,name),'utf8')
  if(!file.endsWith('.vue')){check(source,name);continue}
  const {descriptor}=parseSfc(source)
  for(const script of [descriptor.script,descriptor.scriptSetup])if(script)check(script.content,name)
  if(!descriptor.template)continue
  function walk(node){
   if(node.type===2&&han.test(node.content))failures.push(name+': untranslated text '+node.content)
   if(node.type===5)check('('+node.content.content+')',name)
   for(const prop of node.props??[]){
    if(prop.type===7&&prop.exp)check('('+prop.exp.content+')',name)
    if(prop.type===6&&prop.value&&han.test(prop.value.content)&&!['value','id','class','href'].includes(prop.name))
     failures.push(name+': untranslated attribute '+prop.name)
   }
   for(const child of node.children??[])walk(child)
  }
  walk(parseTemplate(descriptor.template.content))
 }
 for(const [key,value] of Object.entries(english))if(han.test(value))failures.push('en.json: untranslated '+key)
 assert.deepEqual(failures,[])
})
