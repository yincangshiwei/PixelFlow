// 仅供素材卡片和列表显示。保留盘符或共享根、首目录和末两级目录。
export function displayPath(path:string,hasFilename=false){
 const root=path.match(/^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+[\\/]|[\\/])/i)?.[0]??''
 const parts=path.slice(root.length).split(/[\\/]/)
 const tail=hasFilename?3:2
 if(parts.length<=tail+1||parts.includes(''))return path
 const separator=path.includes('\\')?'\\':'/'
 return root+[parts[0],'…',...parts.slice(-tail)].join(separator)
}
