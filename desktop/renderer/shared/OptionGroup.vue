<script setup lang="ts">
import { LockKeyhole } from '@lucide/vue'
const enabled=defineModel<boolean|undefined>({default:undefined})
defineProps<{label:string,hint?:string,locked?:string,requiredBy?:string}>()
</script>
<template>
<section class="option-group" :class="{off:!!locked||enabled===false}">
  <label class="group-head">
    <b>{{label}}</b>
    <span v-if="locked||enabled===false" class="muted reason"><LockKeyhole :size="12"/>{{(locked||hint||$t("未启用"))}}</span>
    <span v-else-if="requiredBy" class="muted reason"><LockKeyhole :size="12"/>{{requiredBy}}</span>
    <slot name="header"/>
    <input v-if="enabled!==undefined" :aria-label="label" type="checkbox" role="switch" :checked="!locked&&enabled" @change="enabled=($event.target as HTMLInputElement).checked" :disabled="!!locked||!!requiredBy">
  </label>
  <fieldset :disabled="!!locked||enabled===false" class="fields"><slot/></fieldset>
  <slot name="after"/>
</section>
</template>
