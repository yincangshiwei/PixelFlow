<script setup lang="ts">
import {computed} from 'vue'
import {ImagePlus,Info} from '@lucide/vue'
import {items} from '../workspace/materials'
import {drafts,feature,mode,stage} from '../workspace/editor'
import {system} from '../workspace/runtimeSettings'
import {results,collection,visible,focused,clearFilter} from '../workspace/gallery'
import {running} from '../jobs/run'
import {choose} from '../workspace/imports'
import Materials from '../workspace/Materials.vue'
import FolderTree from '../workspace/FolderTree.vue'
import {folderView,directory,editingSingle} from '../workspace/mode'
import SingleTools from '../workspace/SingleTools.vue'
import Gallery from './Gallery.vue'
import Single from './Single.vue'
// ImageSR 需要整张图推理，浏览宫格或列表时不为每张缩略图启动放大。
const imageSrOverview=computed(()=>stage.value==='draft'&&feature.value==='upscale'&&drafts.upscale.engine==='imagesr')
</script>
<template>
<section class="studio" tabindex="-1">
 <Materials/>
 <SingleTools v-if="editingSingle"/>
 <Single v-if="mode==='single'&&focused" :current="focused"/>
 <div v-else class="browser-body">
 <FolderTree v-if="folderView"/>
 <div class="browser-content">
 <template v-if="visible.length">
  <p v-if="imageSrOverview" class="row overview-note"><Info/>{{ $t("ImageSR 总览显示原图。双击图片计算单张放大预览。{0}", [system?.imagesr.device==='cpu'?$t("CPU 处理可能需要几分钟或更久。"):'']) }}</p>
  <p v-else-if="stage==='draft'&&feature==='basic_process'&&drafts.basic_process.enable_compress" class="row overview-note"><Info/>{{ $t("总览显示压缩前画面。双击单张查看试压画质和文件大小。") }}</p>
  <Gallery :original="stage==='source'||imageSrOverview"/>
 </template>
 <div v-else class="empty">
  <ImagePlus/>
  <template v-if="results&&!collection.length">
   <b>{{ $t("当前功能还没有处理结果") }}</b><p>{{ $t("点击右下角的三角形按钮开始处理，即可在这里查看已写出的文件。") }}</p>
   <button @click="stage='draft'">{{ $t("返回效果预览") }}</button>
  </template>
  <template v-else-if="items.length">
   <p>{{ $t("没有匹配的素材") }}</p><button @click="clearFilter();directory=''">{{ $t("清除筛选") }}</button>
  </template>
  <template v-else>
   <p>{{ $t("拖入文件或文件夹，也可直接粘贴图片") }}</p>
   <button :disabled="running" @click="choose('files')">{{ $t("选择素材") }}</button>
  </template>
 </div>
 </div></div>
</section>
</template>
<style scoped>
.browser-body{display:flex;flex:1;min-height:0}
.browser-content{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0;container-type:inline-size}
</style>
