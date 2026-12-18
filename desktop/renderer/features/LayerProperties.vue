<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Bold,FolderOpen,AlignLeft,AlignCenter,AlignRight} from '@lucide/vue'
import Field from '../shared/ValueField.vue'
import Positions from '../shared/Positions.vue'
import {type Layer} from '../domain/catalog'
import {acceptImages} from '../domain/importFormats'
import {ratioOf,rounded} from '../domain/layers'
import {useDrafts} from './formContext'
import {current} from '../workspace/materials'
import {layerAssets,assetFor,loadLayerFile,fonts,selectFile} from '../workspace/layerAssets'
import {layerBox} from '../preview/overlays'
const props=defineProps<{layer:Layer,doc:boolean}>()
const l=props.layer
const doc=props.doc
const isText=l.type==='text'
const unit=doc?'cm':'px'
const image=ref<HTMLInputElement>()
const excel=ref<HTMLInputElement>()
const drafts=useDrafts()
const page=drafts.img2doc
const word=computed(()=>doc&&page.format==='DOCX')
const anchored=computed(()=>l.layoutMode==='anchor')
const natural=computed(()=>l.layoutMode==='free'&&l.naturalText)
const ratio=computed(()=>ratioOf(assetFor(l)))
const anchors=['左对齐','居中对齐','右对齐']
const fileFont=ref<HTMLInputElement>()
const allFonts=computed(()=>[...new Set([...fonts.value,l.fontFamily])])
function free(){
 const it=current.value
 if(it){
  const box=layerBox(l,it,doc?page.width_cm:it.w||1,doc?page.height_cm:it.h||1,doc)
  l.x=rounded(Math.max(0,box.left),doc)
  l.y=rounded(Math.max(0,box.top),doc)
 }
 l.layoutMode='free'
}
function setAnchor(key:string){l.anchor=key;l.layoutMode='anchor'}
function chooseAsset(e:Event){
 l.asset=(e.target as HTMLSelectElement).value
 l.fileName=assetFor(l)?.name||''
}
function chooseExcel(e:Event){return selectFile(e,path=>{l.excelFile=path})}
function chooseFont(e:Event){return selectFile(e,path=>{l.fontFamily=path})}
watch([ratio,()=>l.width,()=>l.keepRatio],()=>{
 if(!isText&&l.keepRatio&&!l.limitHeight&&assetFor(l))l.height=Math.max(doc ? .01 : 1,rounded(l.width/ratio.value,doc))
},{immediate:true})
</script>
<template>
<div class="layer-props">
 <template v-if="isText">
  <div class="prop-line source-line">
   <label>来源<select v-model="l.source" aria-label="文字来源">
    <option value="fixed">固定文字</option><option value="filename">文件名</option><option value="excel">Excel 列</option>
   </select></label>
   <input v-if="l.source==='fixed'" aria-label="文字内容" v-model="l.content" placeholder="文字内容">
   <small v-else-if="l.source==='filename'">取{{doc?'每页首图':'图片'}}文件名，不含扩展名</small>
   <small v-else>按文件名匹配表格</small>
  </div>
  <template v-if="l.source==='excel'">
   <div class="prop-line"><input aria-label="表格文件" v-model="l.excelFile" placeholder="Excel 文件路径">
    <button type="button" @click="excel?.click()"><FolderOpen/>选择</button><input hidden type="file" ref="excel" accept=".xlsx" @change="chooseExcel">
   </div>
   <div class="prop-line three"><Field compact label="匹配列" :min="1" :max="100" v-model="l.matchColumn"/>
    <Field compact label="数据列" :min="1" :max="100" v-model="l.dataColumn"/>
    <Field compact label="起始行" :min="1" :max="10000" v-model="l.startRow"/></div>
  </template>
  <div class="text-settings">
   <div class="prop-line type-tools">
    <label>字体<select aria-label="字体" v-model="l.fontFamily"><option v-for="font in allFonts" :key="font" :value="font">{{font.split(/[\\/]/).at(-1)}}</option></select></label>
    <input type="file" hidden ref="fileFont" accept=".ttc,.ttf,.otf" @change="chooseFont">
    <button type="button" class="icon" title="选择字体文件" @click="fileFont?.click()"><FolderOpen/></button>
    <Field compact label="字号" :unit="doc?'pt':'px'" :min="8" :max="200" v-model="l.size"/>
    <button type="button" class="icon" :aria-pressed="l.bold" title="加粗" aria-label="加粗" @click="l.bold=!l.bold"><Bold/></button>
    <input type="color" aria-label="文字颜色" title="文字颜色" :value="l.color.slice(0,7)" @input="l.color=($event.target as HTMLInputElement).value+l.color.slice(7)">
   </div>
   <div v-if="!natural" class="prop-line box-size">
    <Field compact label="框宽" :decimal="doc" :min="doc?0.01:1" :unit="doc?'cm':''" v-model="l.boxWidth"/>
    <select v-if="!doc" aria-label="框宽单位" v-model="l.boxUnit"><option value="percent">%</option><option value="px">px</option></select>
    <Field compact label="框高" :unit="unit" :decimal="doc" v-model="l.boxHeight" title="填 0 自动计算高度"/>
    <label><input type="checkbox" v-model="l.autoWrap">换行</label>
   </div>
   <div v-if="!natural" class="prop-line type-align">
    <div class="row alignment"><button v-for="(icon,i) in [AlignLeft,AlignCenter,AlignRight]" :key="i" type="button" class="icon" :aria-label="anchors[i]" :title="anchors[i]" :aria-pressed="l.align===['left','center','right'][i]" @click="l.align=['left','center','right'][i]"><component :is="icon"/></button></div>
    <select v-model="l.vertical" aria-label="垂直对齐" :disabled="!l.boxHeight" :title="l.boxHeight?'垂直对齐':'框高为 0 时按内容自动增高'"><option value="flex-start">顶端</option><option value="center">居中</option><option value="flex-end">底端</option></select>
   </div>
   <Field compact class="opacity" label="不透明度" :max="100" unit="%" v-model="l.opacity"/>
   <div v-if="!natural" class="prop-line shrink">
    <label><input type="checkbox" v-model="l.autoShrink">自动缩字</label>
    <Field v-if="l.autoShrink" compact label="最小字号" :min="8" :max="l.size" v-model="l.minSize"/>
    <small>{{l.boxHeight===0?'框高 0 为自动':''}}</small>
   </div>
   <label v-if="l.layoutMode==='free'" class="prop-line natural-text"><input type="checkbox" v-model="l.naturalText">按原字号直接绘制，不使用文本框</label>
  </div>
 </template>
 <template v-else>
  <div class="prop-line image-source"><label>图片<select :value="l.asset" aria-label="来源素材" @change="chooseAsset">
    <option v-if="!layerAssets.some(it=>it.id===l.asset)" :value="l.asset" disabled>{{l.fileName||'选择来源'}}</option>
    <option v-for="i in layerAssets" :key="i.id" :value="i.id">{{i.name}} · {{i.dir}}</option></select></label>
   <button type="button" @click="image?.click()"><FolderOpen/>浏览</button>
   <input hidden type="file" :accept="acceptImages" ref="image" @change="loadLayerFile($event,l)">
  </div>
  <div class="image-settings">
   <div class="prop-line">
    <Field compact label="图片宽度" :decimal="doc" :unit="unit" :min="doc?0.01:1" v-model="l.width"/>
    <fieldset :disabled="l.keepRatio&&!l.limitHeight"><Field compact :label="l.keepRatio&&l.limitHeight?'高度上限':'图片高度'" :decimal="doc" :unit="unit" :min="doc?0.01:1" v-model="l.height"/></fieldset>
   </div>
   <div class="prop-line">
    <label><input type="checkbox" v-model="l.keepRatio">锁定比例</label>
    <label><input type="checkbox" v-model="l.fit">超出时缩小</label>
   </div>
   <Field compact label="不透明度" :max="100" unit="%" v-model="l.opacity"/>
  </div>
 </template>
 <div class="prop-line" v-if="doc&&!word">
  <label>排版方式<select v-model="l.placement"><option value="overlay">叠加</option><option value="reserved">占用空间</option></select></label>
  <small v-if="l.placement==='reserved'">页面图片将避开元素</small>
 </div>
 <p v-if="word" class="muted">DOCX 按段落追加，不能指定绝对坐标。</p>
 <div class="placement" v-else>
  <Positions :model-value="anchored?l.anchor:''" @update:model-value="setAnchor"/>
  <div class="placement-controls">
   <div class="prop-line">
    <select aria-label="定位方式" :value="l.layoutMode" @change="($event.target as HTMLSelectElement).value==='anchor'?setAnchor(l.anchor):free()">
     <option value="anchor">九宫格锚定</option><option value="free">自由坐标</option><option value="percent" v-if="l.layoutMode==='percent'">旧版百分比</option>
    </select>
    <label><input type="checkbox" v-model="l.keepInside">限制在画布内</label>
   </div>
   <div v-if="anchored" class="prop-line offset">
    <Field compact label="偏移 X" :decimal="doc" :min="-99999" v-model="l.offsetX"/>
    <Field compact label="偏移 Y" :decimal="doc" :min="-99999" v-model="l.offsetY"/>
    <Field compact label="边距" :decimal="doc" v-model="l.margin"/>
   </div>
   <div v-else class="prop-line">
    <Field compact label="X" :decimal="doc" :unit="l.layoutMode==='percent'?'%':unit" v-model="l.x"/>
    <Field compact label="Y" :decimal="doc" :unit="l.layoutMode==='percent'?'%':unit" v-model="l.y"/>
   </div>
   <small>{{anchored?'偏移与边距单位为 '+unit:'点击左侧九宫格切换锚定'}} · 单张预览可拖动</small>
  </div>
 </div>
</div>
</template>
