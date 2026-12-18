import {createNode,type Edge,type Flow,type FlowNode} from '../domain/workflow.ts'

export type OfficialTemplate={
 name:string,group:string,description:string,create:(model:string)=>Flow
}

// 每次从当前版本的节点默认值新建，不共享参数、节点 ID 或文件系统路径。
// 输出沿用桌面策略。规划时解析本机目录并处理同名冲突。
function template(group:string,name:string,description:string,build:(model:string)=>Pick<Flow,'nodes'|'edges'>):OfficialTemplate{
 return {name,group,description,create:model=>({version:2,name,...build(model)})}
}
function connect(from:FlowNode,to:FlowNode,port:Edge['port']='result'):Edge{
 return {from:from.id,to:to.id,port,input:to.kind==='output'?'data':'images'}
}
function compress(format:'jpg'|'webp',y=0){
 const node=createNode('basic_process',260,y)
 Object.assign(node.params,{enable_format:true,output_format:format,enable_compress:true,compress_mode:'quality',quality:85})
 node.output.name=format==='jpg'?'预览':'网页'
 return node
}
function cutout(model:string){
 const node=createNode('transparent_image',260,0)
 Object.assign(node.params,{enable_matting:true,matting_model:model,enable_layout:false,output_format:'png'})
 node.output.name='抠图'
 return node
}
function pdf(x:number,name:string){
 const node=createNode('img2doc',x,0)
 Object.assign(node.params,{format:'PDF',count_per_page:4,max_cols:2,width_cm:21,height_cm:29.7,keep_ratio:true,row_align:'center'})
 node.output.name=name
 return node
}

export const officialTemplates:OfficialTemplate[]=[
 template('压缩转换','JPG 批量压缩','将当前素材转为质量 85% 的 JPG 副本。',()=>{
  const source=createNode('source',0,0),jpg=compress('jpg')
  return {nodes:[source,jpg],edges:[connect(source,jpg)]}
 }),
 template('压缩转换','JPG 与 WebP 双格式','并行生成 JPG 预览图和 WebP 网页图，分目录保存。',()=>{
  const source=createNode('source',0,95),jpg=compress('jpg'),webp=compress('webp',190)
  return {nodes:[source,jpg,webp],edges:[connect(source,jpg),connect(source,webp)]}
 }),
 template('商品图片','白底商品图','裁去透明边缘，将主体居中放到 3000 × 3000 白底，输出 JPG。无需模型。',model=>{
  const source=createNode('source',0,0),product=createNode('transparent_image',260,0)
  Object.assign(product.params,{enable_matting:false,matting_model:model,enable_trim:true,enable_layout:true,
   canvas_color:'#FFFFFF',subject_percent:80,subject_position:'center',output_format:'jpg'})
  product.output.name='白底商品图'
  return {nodes:[source,product],edges:[connect(source,product)]}
 }),
 template('商品图片','抠图留档与并行压缩','用本机抠图模型保存透明 PNG 并排成 PDF，同时压缩原图为 JPG。',model=>{
  const source=createNode('source',0,95),matte=cutout(model),doc=pdf(520,'抠图排版'),jpg=compress('jpg',190)
  return {nodes:[source,matte,doc,jpg],edges:[connect(source,matte),connect(matte,doc,'saved'),connect(source,jpg)]}
 }),
 template('文档排版','图片排版 PDF','将图片等比排入 A4 竖版 PDF，每页四张。',()=>{
  const source=createNode('source',0,0),doc=pdf(260,'图片排版')
  return {nodes:[source,doc],edges:[connect(source,doc)]}
 }),
 template('文档排版','抠图与排版','用本机模型抠图后每页排四张，仅保存 PDF。',model=>{
  const source=createNode('source',0,0),matte=cutout(model),doc=pdf(520,'抠图排版'),out=createNode('output',780,0)
  matte.output.enabled=doc.output.enabled=false
  out.params.name=doc.output.name
  return {nodes:[source,matte,doc,out],edges:[connect(source,matte),connect(matte,doc),connect(doc,out)]}
 })
]
