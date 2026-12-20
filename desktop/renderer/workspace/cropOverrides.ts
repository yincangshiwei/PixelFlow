import {reactive,ref} from 'vue'
import type {CropBox} from '../domain/geometry'

// 只绑定这一批的素材及原图版本，不写入可复用的规则。
export const cropOverrides=reactive(new Map<string,CropBox & {version:string}>())
export const sizePreview=ref(0)
