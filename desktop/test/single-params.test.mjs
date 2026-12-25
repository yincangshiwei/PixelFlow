import test from 'node:test'
import assert from 'node:assert/strict'
import {singleDefaults,features} from '../renderer/domain/catalog.ts'
import {changedSingleParams} from '../renderer/domain/singleParams.ts'

test('单图默认参数和停用的输入不会创建编辑',()=>{
  const p=singleDefaults('ben2')
  assert.equal(p.metadata_edit.enable_convert,false)
  assert.equal(p.transparent_image.enable_matting,false)
  assert.equal(p.transparent_image.matting_smart,true)
  for(const f of features)assert.equal(changedSingleParams(f,p),false,f)
  Object.assign(p.basic_process,{output_format:'jpg',quality:35,dpi:600,enable_rename:true})
  Object.assign(p.metadata_edit.fields.title,{value:'测试',source:'filename'})
  Object.assign(p.transparent_image,{matting_refine:true,ben3_hypothesis:'2',matting_smart:false,
    matting_protect_interior:true,jpg_background:'#FFFFFF'})
  p.upscale.quality=80
  p.upscale.engines.imagesr.factor='3'
  p.upscale.engines.dlss5.target_scale=8
  for(const f of features)assert.equal(changedSingleParams(f,p),false,f)
})

test('启用处理、修改输出或应用图层都会创建编辑，复原后允许切换',()=>{
  const p=singleDefaults('ben3')
  function toggle(feature,field,key,value){
    const before=field[key]
    field[key]=value
    assert.equal(changedSingleParams(feature,p),true,feature+'.'+key)
    field[key]=before
    assert.equal(changedSingleParams(feature,p),false,feature+'.'+key)
  }
  for(const key of ['enable_compress','enable_format','enable_dpi'])toggle('basic_process',p.basic_process,key,true)
  toggle('metadata_edit',p.metadata_edit,'clear_all',true)
  toggle('metadata_edit',p.metadata_edit,'enable_convert',true)
  toggle('metadata_edit',p.metadata_edit.fields.title,'enabled',true)
  toggle('transparent_image',p.transparent_image,'enable_matting',true)
  toggle('transparent_image',p.transparent_image,'enable_trim',false)
  toggle('transparent_image',p.transparent_image,'canvas_w',1280)
  toggle('transparent_image',p.transparent_image,'output_format','jpg')
  toggle('upscale',p.upscale,'engine','imagesr')
  toggle('upscale',p.upscale.engines.dlss5,'use_multi_pass',true)
  toggle('upscale',p.upscale.engines.dlss5,'automatic_mask',true)
  toggle('image_overlay',p.image_overlay,'elements',[{type:'text'}])
  toggle('image_overlay',p.image_overlay,'output_format','webp')
})
