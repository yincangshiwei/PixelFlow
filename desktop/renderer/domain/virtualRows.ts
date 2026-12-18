// 空白占位也是一个网格行，行距由 CSS 加一次。
export function rowWindow(length:number, columns:number, stride:number, gap:number, top:number, height:number){
 const total=Math.ceil(length/columns)
 const first=Math.max(0,Math.min(total-1,Math.floor(top/stride))-2)
 const end=Math.min(total,Math.max(first+3,Math.ceil((top+height)/stride)+2))
 return {start:first*columns, end:Math.min(length,end*columns),
   before:Math.max(0,first*stride-gap),after:Math.max(0,(total-end)*stride-gap)}
}
