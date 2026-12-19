<script setup lang="ts">
import {positions,placeNames} from '../domain/catalog'
const pos=defineModel<string>({required:true})
</script>
<template><div class="anchor-pad"><button v-for="(key,i) in positions" :key="key" type="button" :aria-label="$t(placeNames[i])" :title="$t(placeNames[i])" :aria-pressed="pos===key" @click="pos=key"><i/></button></div></template>
