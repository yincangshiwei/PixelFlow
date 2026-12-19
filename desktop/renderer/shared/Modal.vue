<script setup lang="ts">
import {onMounted,ref} from 'vue'
import {X} from '@lucide/vue'
import {popup,notice} from './browser'
defineProps<{title:string,small?:boolean,locked?:boolean}>()
const el=ref<HTMLDialogElement>()
onMounted(()=>{notice.value='';el.value?.showModal()})
</script>
<template>
<Teleport to="#modals">
  <dialog ref="el" :aria-label="title" :class="{small}" @cancel.prevent="!locked&&(popup='')" @click.self="!locked&&(popup='')">
   <div class="dialog-inner"><header class="panel-head"><h2>{{title}}</h2><button class="icon quiet" :disabled="locked" :aria-label="$t('关闭')" @click="popup=''"><X/></button></header>
   <div class="dialog-content"><slot/><p v-if="notice" role="status">{{$t(notice)}}</p></div></div>
 </dialog>
</Teleport>
</template>
