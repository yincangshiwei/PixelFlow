import type {HardwareSnapshot,ResidentModel} from '../../../contracts/responses.mts'

type Translate=(text:string,params?:unknown[])=>string
type Hardware=HardwareSnapshot|null|undefined
type Row={label:string,value:string,detail?:string}

// 只简化状态栏的商品名称，详情和复制内容保留系统报告的完整型号。
function shortCPU(name:string){
  return name.replace(/\((?:R|TM)\)|[®™]/gi,'').replace(/^\d+(?:st|nd|rd|th) Gen /i,'')
    .replace(/\s+(?:CPU\s+)?@\s*[\d.]+\s*GHz$/i,'').replace(/\s+(?:\d+-Core )?Processor$/i,'')
    .replace(/\bPentium Gold (G\d+)/i,'Pentium $1').replace(/\s+/g,' ').trim()
}
function shortGPU(name:string){
  return name.replace(/\((?:R|TM)\)|[®™]/gi,'').replace(/^NVIDIA (?:GeForce )?/i,'')
    .replace(/^Intel (UHD|HD|Iris) Graphics /i,'$1 ').replace(/ GPU$/i,'').trim()
}
function topology(data:Hardware,t:Translate){
  const cores=data?.cpu_physical_cores,threads=data?.cpu_logical_cores
  if(cores&&threads)return t('{0} 核 {1} 线程',[cores,threads])
  if(cores)return t('{0} 核',[cores])
  return threads?t('{0} 线程',[threads]):''
}

export function deviceLabels(data:Hardware,t:Translate){
  const name=shortCPU(data?.cpu_name??'')
  const counts=topology(data,t)
  const cpu=name&&counts?t('{0}，{1}',[name,counts]):name
  const cards=data?.gpus??[]
  const gpu=shortGPU((cards.find(g=>/\bNVIDIA\b/i.test(g.name))??cards[0])?.name??'')
  // 摘要中的显卡仅代表本机硬件。是否启用 CUDA 以抠图进程返回的设备为准。
  return [cpu&&gpu?cpu+' · '+gpu:'',cpu||gpu,t('设备信息')].filter(Boolean)
}

function capacity(mib:number){
  return mib>=1024?(mib/1024).toFixed(1)+' GiB':Math.round(mib)+' MiB'
}

export function deviceRows(data:Hardware,session:ResidentModel|null,t:Translate,phase:''|'loading'|'releasing'=''):Row[]{
  const unknown=t('未检测到')
  const cards=data?.gpus??[]
  const rows:Row[]=[
    {label:'CPU',value:data?.cpu_name||unknown,detail:topology(data,t)},
    {label:t('内存'),value:data?.memory_total_mib?capacity(data.memory_total_mib):unknown},
  ]
  if(!cards.length)rows.push({label:t('显卡'),value:unknown})
  for(const card of cards){
    const detail=[card.driver_version&&t('驱动 {0}',[card.driver_version]),
      card.vram_mib&&t('报告显存 {0}',[capacity(card.vram_mib)])].filter(Boolean).join(' · ')
    rows.push({label:t('显卡'),value:card.name,detail})
  }
  const backend=session?.device==='cuda'?'GPU (CUDA)':session?.device==='cpu'?'CPU':unknown
  const status=phase==='loading'?t('正在加载抠图模型…'):phase==='releasing'?t('正在释放模型…'):
    session?session.model.toUpperCase()+' · '+backend:t('未加载抠图模型')
  rows.push({label:t('抠图推理'),value:status},
    {label:t('操作系统'),value:[data?.os_name,data?.os_version].filter(Boolean).join(' ')||unknown})
  return rows
}

export function deviceText(rows:Row[],version:string){
  return [version,...rows.map(row=>[row.label,row.value,row.detail].filter(Boolean).join('  '))].join('\n')
}
