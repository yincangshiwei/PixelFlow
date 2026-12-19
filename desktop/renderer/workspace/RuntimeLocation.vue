<script setup lang="ts">
import {Copy,FolderOpen} from '@lucide/vue'
import {copy} from '../shared/browser'
defineProps<{label:string,path:string}>()
</script>
<template>
 <details class="runtime-location">
  <summary><FolderOpen/>{{label}}</summary>
  <div class="row">
   <code class="flex">{{path}}</code>
   <button class="link" @click="copy(path)"><Copy/>{{ $t("复制路径") }}</button>
  </div>
 </details>
</template>
