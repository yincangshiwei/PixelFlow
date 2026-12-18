import {inject,type InjectionKey} from 'vue'
import type {Drafts} from '../domain/catalog'
import {drafts} from '../workspace/editor'

// A node editor provides an isolated copy. Ordinary tools edit the workbench draft.
export const formDrafts:InjectionKey<Drafts>=Symbol('formDrafts')
export const nodeRenameLock:InjectionKey<string>=Symbol('nodeRenameLock')
export const useDrafts=()=>inject(formDrafts,drafts)
