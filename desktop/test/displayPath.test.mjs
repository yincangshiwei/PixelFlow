import {test} from 'node:test'
import assert from 'node:assert/strict'
import {displayPath} from '../renderer/domain/displayPath.ts'

test('素材目录和输出文件路径分别保留第一层与末两级文件夹',()=>{
 assert.equal(displayPath('H:\\a\\b\\c\\d\\e\\f\\111.jpg',true),'H:\\a\\…\\e\\f\\111.jpg')
 assert.equal(displayPath('H:/a/b/c/d/e/f'),'H:/a/…/e/f')
 assert.equal(displayPath('/产品/2026/内景/甲/同名.png',true),'/产品/…/内景/甲/同名.png')
 assert.equal(displayPath('a/b/c/d'),'a/…/c/d')
 assert.equal(displayPath('//server/share/a/b/c/d'),'//server/share/a/…/c/d')
 for(const dir of ['','H:\\','C:/a','/a/b','H:\\a\\b\\c','\\\\server\\share\\a\\b\\c']){
   assert.equal(displayPath(dir),dir)
   assert.equal(displayPath(dir+'/a.jpg',true),dir+'/a.jpg')
 }
})
