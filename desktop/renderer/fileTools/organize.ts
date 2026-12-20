export function separatorError(value:string){
  return [...value].length>32||/[\\/\x00-\x1f\x7f-\x9f]/.test(value)?
    '分隔符最多 32 个字符，不能包含斜线或控制字符':''
}

const prefixDefaults={prefix_separator:'',prefix_part:1}
export function upgradeRename(params:Record<string,unknown>){
  const next:Record<string,unknown>={...prefixDefaults,...params}
  if(next.group==='sku')next.group='prefix'
  if(typeof next.template==='string')next.template=next.template.replaceAll('{sku}','{prefix}')
  return next
}

export function defaults(tool:string):Record<string,any>{
  if(tool==='archive')return {rule:'date',secondary:'',pattern:'^[^_\\s-]+'}
  return {
    template:'{name}_{n}',position:0,delete:0,insert:'',pattern:'',replacement:'',
    group:'all',start:1,digits:3,...prefixDefaults,
    excel_file:'',match_column:1,data_column:2,excel_row_start:2
  }
}
