<script setup lang="ts">
import {type Item} from '../domain/catalog'
import Scene from './Scene.vue'
defineProps<{item:Item}>()
</script>
<template><Scene :item="item" original/></template>
