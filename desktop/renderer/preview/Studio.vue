<script setup lang="ts">
import {FilePlus2,FolderPlus,ImagePlus} from '@lucide/vue'
import {mode,stage} from '../workspace/editor'
import {results,collection,visible,focused,clearFilter,viewDirectory as directory,showAllPreviews} from '../workspace/gallery'
import {hiddenCount} from '../workspace/resultPreviews'
import {choose,importLocked} from '../workspace/imports'
import Materials from '../workspace/Materials.vue'
import FolderTree from '../workspace/FolderTree.vue'
import {folderView,editingSingle} from '../workspace/mode'
import SingleTools from '../workspace/SingleTools.vue'
import Gallery from './Gallery.vue'
import Single from './Single.vue'
</script>
<template>
<section class="studio" tabindex="-1">
 <Materials/>
 <SingleTools v-if="editingSingle"/>
 <Single v-if="mode==='single'&&focused" :current="focused"/>
 <div v-else class="browser-body">
 <FolderTree v-if="folderView"/>
 <div class="browser-content">
 <Gallery v-if="visible.length" :original="!results"/>
 <div v-else class="empty">
  <ImagePlus/>
  <template v-if="results&&!collection.length&&hiddenCount">
   <b>{{ $t("预览已清空") }}</b><p>{{ $t("原始素材、磁盘文件和批次记录均已保留。") }}</p>
   <button @click="showAllPreviews">{{ $t("恢复全部预览") }}</button>
  </template>
  <template v-else-if="results&&!collection.length">
   <b>{{ $t("当前功能还没有处理结果") }}</b><p>{{ $t("点击右下角的三角形按钮开始处理，即可在这里查看已写出的文件。") }}</p>
   <button @click="stage='source'">{{ $t("原始素材") }}</button>
  </template>
  <template v-else-if="collection.length">
   <p>{{ $t("没有匹配的素材") }}</p><button @click="clearFilter();directory=''">{{ $t("清除筛选") }}</button>
  </template>
  <template v-else>
   <p>{{ $t("拖入文件或文件夹，也可直接粘贴图片") }}</p>
   <fieldset class="row choose-material" :disabled="importLocked()" :aria-label="$t('选择素材')">
    <button :title="$t('选择图片、相机 RAW 或 HTML、DOCX、PDF 文档抽图')" @click="choose('files')"><FilePlus2/>{{ $t("选择文件") }}</button>
    <button :title="$t('递归添加文件夹里的图片和文档内嵌图')" @click="choose('folders')"><FolderPlus/>{{ $t("选择文件夹") }}</button>
   </fieldset>
  </template>
 </div>
 </div></div>
</section>
</template>
<style scoped>
.browser-body{display:flex;flex:1;min-height:0}
.browser-content{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0;container-type:inline-size}
.choose-material{flex-wrap:wrap;justify-content:center;color:var(--ink)}
</style>
