// 主进程内部客户端。解释器和数据目录由宿主决定，不传给渲染进程。
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { isAbsolute, resolve } from 'node:path'
import { maxBytes, protocolVersion, type Requests } from '../../contracts/requests.mts'
import type { JobEvent, Responses, WorkflowEvent } from '../../contracts/responses.mts'
import {describeError,safeText} from '../diagnostics.mts'
import {waitForPreviews} from '../preview-wait.mts'

type Pending = { resolve(value: unknown): void, reject(error: Error): void }
type Listener = (event: JobEvent) => void
const isObject = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)

export class EngineClient {
  private readonly child: ChildProcessWithoutNullStreams
  private readonly pending = new Map<string, Pending>()
  private readonly previews = new Set<Promise<unknown>>()
  private readonly listeners = new Set<Listener>()
  private readonly workflowListeners = new Set<(event: WorkflowEvent) => void>()
  private readonly exited: Promise<void>
  private stopped = false
  problem = ''

  static async connect(python: string, dataDir: string, frozen=false, resourceRoot?:string) {
    const client = new EngineClient(python, dataDir, frozen,resourceRoot)
    const timeout = setTimeout(() => {
      // 此时还没有下发任务。仅回收未完成握手的子进程。
      client.fail(Error('引擎启动超时'))
      client.child.kill()
    }, 30_000)
    try {
      const reply = await client.request('hello', {})
      if (reply.protocol_version !== protocolVersion || reply.max_bytes !== maxBytes)
        throw Error('引擎协议版本不兼容')
      return client
    } catch (error) {
      await client.close()
      throw error
    } finally {
      clearTimeout(timeout)
    }
  }

  private constructor(python: string, dataDir: string, frozen:boolean,resourceRoot?:string) {
    if (!isAbsolute(python) || !isAbsolute(dataDir)) throw Error('请使用绝对路径')
    const child = this.child = spawn(python, [...(frozen?[]:['-X','utf8','-m','engine']), '--data-dir', dataDir,
      ...(resourceRoot?['--resource-root',resourceRoot]:[])], {
      cwd: frozen ? resolve(python, '..') : resolve(import.meta.dirname, '../..'), windowsHide: true, shell: false,
    })
    this.exited = new Promise(done => child.once('close', () => done()))
    child.once('error', error => this.fail(error))
    child.stdin.on('error', error => this.fail(error))
    let diagnostics=''
    child.stderr.setEncoding('utf8').on('data',(chunk:string)=>{
      diagnostics=(diagnostics+chunk).slice(-32768)
    })
    child.once('close',(code,signal)=>{
      const tail=safeText(diagnostics).trim().slice(-12000)
      this.fail(Error('引擎退出，运行中的任务需核对日志和文件（退出码 '+(code??signal)+'）'+(tail?'\n'+tail:'')))
    })
    let rest = Buffer.alloc(0)
    child.stdout.on('data', (chunk: Buffer) => {
      rest = Buffer.concat([rest, chunk])
      let end: number
      while ((end = rest.indexOf(10)) !== -1) {
        if (end > maxBytes) return this.fail(Error('引擎消息过长'))
        const line = rest.subarray(0, end)
        rest = rest.subarray(end + 1)
        try {
          this.receive(JSON.parse(line.toString('utf8')))
        } catch {
          this.fail(Error('引擎返回无效消息'))
          return
        }
      }
      if (rest.length > maxBytes) this.fail(Error('引擎消息过长'))
    })
  }

  async request<K extends keyof Requests>(
    method: K, params: Requests[K], requestId: string = randomUUID(),
  ): Promise<Responses[K]> {
    // 独立看图窗口也会读预览，渲染器无法观测这些请求。等同一引擎的旧预览退出后，
    // 在本轮事件循环内写入配置命令。引擎按输入顺序执行，该命令之后的预览使用新配置。
    if (this.previews.size && (method === 'runtime.start' || method === 'runtime.update')) {
      const keys = method === 'runtime.update' ? Object.keys((params as Requests['runtime.update']).patch || {}) : []
      if (!keys.length || keys.some(key => key !== 'batchAcceleration' && key !== 'mattingIdle')) {
        await waitForPreviews(this.previews)
      }
    }
    if (this.stopped) throw Error('引擎已关闭')
    if (!requestId.trim() || requestId.length > 128 || /\p{C}/u.test(requestId))
      throw Error('请求编号无效')
    if (this.pending.has(requestId)) throw Error('该请求仍在处理')
    const line = JSON.stringify({protocol_version: protocolVersion, request_id: requestId, method, params})
    if (Buffer.byteLength(line) > maxBytes) throw Error('请求过长，请分批处理')
    const result = new Promise<Responses[K]>((resolve, reject) => {
      this.pending.set(requestId, {resolve: data => resolve(data as Responses[K]), reject})
      this.child.stdin.write(line + '\n')
    })
    if (!['preview.request','result.open','workflow.open','runtime.matting'].includes(method)) return result
    this.previews.add(result)
    try { return await result } finally { this.previews.delete(result) }
  }

  onJobEvent(listener: Listener) {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  onWorkflow(listener:(event:WorkflowEvent)=>void){
    this.workflowListeners.add(listener)
    return ()=>this.workflowListeners.delete(listener)
  }

  private receive(message: unknown) {
    if (!isObject(message) || message.protocol_version !== protocolVersion) throw Error()
    if (message.method === 'workflow.event'){
      const event=message.params
      if(!isObject(event)||typeof event.run_id!=='string'||!Number.isSafeInteger(event.attempt)
         ||typeof event.seq!=='number'||!Number.isSafeInteger(event.seq)||event.seq<1
         ||event.node_id!==null&&typeof event.node_id!=='string'||typeof event.type!=='string'
         ||typeof event.time!=='string'||!isObject(event.payload))throw Error()
      for(const listener of this.workflowListeners){
        try{listener(event as WorkflowEvent)}catch(e){console.error('工作流事件订阅失败',e)}
      }
      return
    }
    if (message.method === 'job.event') {
      const event = message.params
      if (!isObject(event) || typeof event.job_id !== 'string' || typeof event.session_id !== 'string'
          || typeof event.feature_id !== 'string' || typeof event.time !== 'string'
          || typeof event.seq !== 'number' || !Number.isSafeInteger(event.seq) || event.seq < 1
          || typeof event.type !== 'string' || !isObject(event.payload)) throw Error()
      for (const listener of this.listeners) {
        try { listener(event as JobEvent) } catch (error) { console.error('事件订阅失败', error) }
      }
      return
    }
    if (typeof message.request_id !== 'string') throw Error()
    const request = this.pending.get(message.request_id)
    if (!request) throw Error()
    const {error, result} = message
    if (isObject(error) && typeof error.message === 'string' && typeof error.code === 'string')
      request.reject(Object.assign(Error(error.message), {code: error.code}))
    else if (isObject(result)) request.resolve(result)
    else throw Error()
    this.pending.delete(message.request_id)
  }

  private fail(reason: Error) {
    if(!this.problem)this.problem=describeError(reason)
    this.stopped = true
    for (const request of this.pending.values()) request.reject(Error(this.problem))
    this.pending.clear()
    this.listeners.clear()
    this.workflowListeners.clear()
    if (!this.child.stdin.writableEnded) this.child.stdin.end()
  }

  get ended() { return this.exited }
  terminate() { this.child.kill() }

  close() {
    this.stopped = true
    if (!this.child.stdin.writableEnded) this.child.stdin.end()
    return this.exited
  }
}
