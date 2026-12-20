import {metaNames} from '../domain/catalog.ts'

export const columns:Record<string,string>={
  name:'文件名',path:'完整路径',format:'格式',width:'宽度 (px)',height:'高度 (px)',bytes:'体积 (B)',
  dpi_x:'水平 DPI',dpi_y:'垂直 DPI',...metaNames,date:'拍摄日期',model:'设备型号',error:'错误与提示'
}
export function defaults(tool:string):Record<string,any>{
  return tool==='info'?{
    basename:'PixelFlow',columns:Object.keys(columns).filter(key=>!Object.hasOwn(metaNames,key)&&key!=='date'&&key!=='model')
  }:{
    min_width:0,max_width:0,min_height:0,max_height:0,min_kb:0,max_kb:0,
    ratio_w:0,ratio_h:0,tolerance:0,alpha:'any',formats:[]
  }
}
