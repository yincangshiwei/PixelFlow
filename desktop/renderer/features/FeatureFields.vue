<script setup lang="ts">
import Transparent from './Transparent.vue'
import Basic from './Basic.vue'
import Upscale from './Upscale.vue'
import Document from './Document.vue'
import Layers from './Layers.vue'
import Metadata from './Metadata.vue'
import type {Feature} from '../domain/catalog'
import {useDrafts} from './formContext'
defineProps<{feature:Feature}>()
const drafts=useDrafts()
</script>
<template>
 <Transparent v-if="feature==='transparent_image'"/>
 <Basic v-else-if="feature==='basic_process'"/>
 <Upscale v-else-if="feature==='upscale'"/>
 <Document v-else-if="feature==='img2doc'"/>
 <Layers v-else-if="feature==='image_overlay'" :layers="drafts.image_overlay.elements"/>
 <Metadata v-else/>
</template>
