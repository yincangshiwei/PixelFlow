import {randomBytes,timingSafeEqual} from 'node:crypto'
import {createServer,type IncomingMessage,type ServerResponse,type Server} from 'node:http'
import {lstatSync,writeFileSync,renameSync,unlinkSync,existsSync} from 'node:fs'
import {join} from 'node:path'
import {agentVersion,skillVersion} from '../agent.mts'

export const agentFields={
  capabilities:['skill_version'],list_templates:[],get_template:['name','official','folders'],
  save_template:['name','flow','group','description','overwrite'],
  plan_workflow:['flow','inputs','output_dir'],run_workflow:['plan_id'],
  job_status:['run_id'],cancel_workflow:['run_id']
} as const
export type AgentAction=keyof typeof agentFields
type Handler=(action:AgentAction,args:Record<string,unknown>,check:()=>void)=>Promise<unknown>

function remove(file:string){
  try{unlinkSync(file)}catch(error){if((error as NodeJS.ErrnoException).code!=='ENOENT')throw error}
}

// 仅桌面主进程持有服务。认证在读取正文前完成，浏览器来源及跨站预检均拒绝。
export class AgentServer {
  private current?:Server
  private port=0
  private changing=false
  readonly config:string
  private readonly preference:string
  constructor(private directory:string,private handle:Handler,private prepare:()=>void){
    this.config=join(directory,'connection.json')
    this.preference=join(directory,'enabled')
  }
  get enabled(){return !!this.port}
  get endpoint(){return this.enabled?'http://127.0.0.1:'+this.port+'/v1/':''}
  private checkDirectory(){
    const folder=lstatSync(this.directory,{throwIfNoEntry:false})
    if(folder&&!folder.isDirectory())throw Error('Invalid Agent connection directory')
  }
  async restore(){
    this.checkDirectory()
    if(lstatSync(this.preference,{throwIfNoEntry:false})?.isFile())await this.configure(true)
    else remove(this.config)
  }
  async configure(enabled:boolean){
    if(this.changing)throw Error('Agent service is changing')
    this.checkDirectory()
    if(!enabled){
      remove(this.preference)
      this.stop()
      return
    }
    if(this.enabled)return
    this.changing=true
    const token=randomBytes(32).toString('hex')
    const server=createServer({maxHeaderSize:8192,requestTimeout:15000,headersTimeout:10000},(req,res)=>{
      void this.serve(req,res,token,()=>this.current===server&&this.enabled)
    })
    server.maxConnections=16
    try{
      this.prepare()
      this.current=server
      await new Promise<void>((resolve,reject)=>{
        server.once('error',reject)
        server.listen(0,'127.0.0.1',()=>resolve())
      })
      const address=server.address()
      if(!address||typeof address==='string'||this.current!==server)throw Error('Agent service unavailable')
      const file=this.config+'.new'
      remove(file)
      writeFileSync(file,JSON.stringify({port:address.port,token,version:agentVersion,skill_version:skillVersion}),{flag:'wx',mode:0o600})
      renameSync(file,this.config)
      if(!existsSync(this.preference))writeFileSync(this.preference,'1',{flag:'wx',mode:0o600})
      this.port=address.port
    }catch(error){
      this.stop()
      throw error
    }finally{this.changing=false}
  }
  stop(){
    if(!this.current)return
    this.port=0
    this.current.close()
    this.current.closeAllConnections()
    this.current=undefined
    this.checkDirectory()
    remove(this.config)
  }
  private async serve(req:IncomingMessage,res:ServerResponse,token:string,live:()=>boolean){
    const reply=(code:number,body:unknown)=>{
      if(res.destroyed||res.headersSent)return
      const content=JSON.stringify(body)
      res.writeHead(code,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store',Connection:'close'})
      res.end(content)
    }
    const fail=(status:number,error:string)=>reply(status,{ok:false,error})
    try{
      const auth=Buffer.from(req.headers.authorization??'')
      const expected=Buffer.from('Bearer '+token)
      if(!live()||req.headers.host!=='127.0.0.1:'+this.port||req.headers.origin!==undefined||
        auth.length!==expected.length||!timingSafeEqual(auth,expected))return fail(403,'Access denied')
      const action=req.url?.match(/^\/v1\/([a-z_]+)$/)?.[1] as AgentAction
      if(req.method!=='POST'||!Object.hasOwn(agentFields,action))return fail(404,'Unknown workflow action')
      if(req.headers['content-type']?.split(';')[0].trim().toLowerCase()!=='application/json')return fail(415,'Expected application/json')
      const chunks:Buffer[]=[]
      let bytes=0
      for await(const part of req){
        if((bytes+=part.length)>4194304)return fail(413,'Request exceeds 4 MiB')
        chunks.push(part)
      }
      let args
      try{args=JSON.parse(new TextDecoder('utf8',{fatal:true}).decode(Buffer.concat(chunks)))}
      catch{return fail(400,'Expected a UTF-8 JSON object')}
      const fields:readonly string[]=agentFields[action]
      if(!args||typeof args!=='object'||Array.isArray(args)||Object.keys(args).some(k=>!fields.includes(k)))
        return fail(400,'Unexpected workflow arguments')
      const check=()=>{if(!live()||res.destroyed)throw Error('Agent connection closed')}
      check()
      const result=await this.handle(action,args,check)
      reply(200,{ok:true,result})
    }catch(e){fail(400,e instanceof Error?e.message:'Workflow request failed')}
  }
}
