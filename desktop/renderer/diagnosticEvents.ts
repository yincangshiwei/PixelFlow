import type {App} from 'vue'
import {errorStack,safeText} from '../diagnostics.mts'

export function reportError(source:string,error:unknown){
  const stack=errorStack(error)
  console.error(source+' '+(stack.length>256*1024?'[oversized error omitted]':safeText(stack)))
}

export function observeRenderer(app:App){
  app.config.errorHandler=(error,_component,info)=>reportError('Vue '+info,error)
  window.addEventListener('error',event=>reportError('window.error',event.error??event.message))
  window.addEventListener('unhandledrejection',event=>reportError('unhandledrejection',event.reason))
}
