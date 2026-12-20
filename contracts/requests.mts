// 由 node contracts/generate.mjs 生成，勿手改。
export const protocolVersion = 1
export const maxBytes = 4194304
export type Policy = { mode: "desktop" | "custom" | "copy" | "overwrite", root_dir?: string, auto_subfolder?: boolean, keep_structure?: boolean, file_overwrite?: boolean }
export type Viewport = { max_size: number, tile?: Tile, encoding_preview?: boolean, interactive?: boolean }
export type Tile = { x: number, y: number, width: number, height: number }
export interface Requests {
  "hello": Record<string, never>
  "single.apply": { entry_id: string, source_version: string, edit_id?: string, feature_id: string, options: Record<string, unknown> }
  "single.info": { entry_id: string, source_version: string, edit_id?: string, target?: string }
  "single.discard": { entry_id: string, source_version: string, edit_ids: string[] }
  "single.save": { entry_id: string, source_version: string, edit_id?: string, target: string, target_version?: string }
  "feature.list": Record<string, never>
  "import.add": { paths: string[], source?: "paste" | "drop" | "file", page_size?: number }
  "import.page": { cursor: string }
  "import.clear": Record<string, never>
  "file.manage": { entry_id: string, source_version: string, path: string, action: "properties" | "rename" | "copy" | "move" | "trash", destination?: string, auto_number?: boolean }
  "file.mkdir": { parent: string, name: string }
  "files.analyze": { tool: "check" | "info" | "archive" | "rename" | "dedupe", options: Record<string, unknown>, policy?: Policy, entry_ids?: string[], all_entries?: string }
  "files.execute": { plan_id: string }
  "files.undo": { undo_id: string }
  "files.status": { job_id: string, offset?: number }
  "files.cancel": { job_id: string }
  "preset.list": { feature_id: string, schema_version: 1 }
  "preset.load": { feature_id: string, schema_version: 1, name: string }
  "preset.save": { feature_id: string, schema_version: 1, name: string, options: Record<string, unknown>, overwrite?: boolean, legacy?: boolean }
  "preset.delete": { feature_id: string, schema_version: 1, name: string }
  "output.plan": { feature_id: string, schema_version: 1, entry_ids?: string[], all_entries?: string, options: Record<string, unknown>, policy: Policy, output_names?: Record<string, unknown>, page_size?: number }
  "output.page": { cursor: string }
  "batch.start": { plan_id: string, confirm_overwrite?: boolean, replace_unfinished?: boolean }
  "batch.cancel": { session_id: string, job_id: string }
  "batch.resume": { session_id: string, job_id: string, mode: "resume" | "retry" }
  "job.replay": { feature_id?: string, job_id: string, after?: number }
  "import.remove": { entry_ids: string[] }
  "import.refresh": { entry_ids: string[] }
  "preview.request": { entry_id: string, source_version: string, revision: number, feature_id: string, schema_version: 1, purpose: "source" | "draft", options: Record<string, unknown>, viewport: Viewport, slot?: string, order?: number, entry_ids?: string[], all_entries?: string, page?: number, edit_id?: string }
  "result.open": { feature_id: string, session_id: string, job_id: string, entry_id: string, output_version: string, artifact: "main" | "matting" | "source", viewport: Viewport, page?: number, revision?: number, slot?: string }
  "session.list": Record<string, never>
  "session.snapshot": { session_id: string, job_id: string, offset?: number, limit?: number }
  "metadata.read": { entry_id: string, source_version: string, edit_id?: string }
  "font.list": Record<string, never>
  "asset.info": { path: string }
  "runtime.get": Record<string, never>
  "runtime.matting": { model: "ben3" | "ben2" | "rmbg2", action: "load" | "release" }
  "runtime.monitor": Record<string, never>
  "runtime.visibility": { hidden: boolean }
  "runtime.update": { patch: Record<string, unknown> }
  "runtime.start": { action: "detect" | "check_env" | "verify" | "diagnose" | "install_uv" | "repair" | "rebuild" | "download" | "install_dlss" | "install_imagesr" | "download_imagesr" | "verify_imagesr", model?: "ben3" | "ben2" | "rmbg2" }
  "runtime.cancel": { id: string }
  "preview.cancel": { slot: string, revision: number }
  "preset.peek": { feature_id: string, schema_version: 1, name: string }
  "preset.validate": { feature_id: string, schema_version: 1, options: Record<string, unknown>, legacy?: boolean }
  "preset.rename": { feature_id: string, schema_version: 1, name: string, new_name: string }
  "migration.import": { root: string }
  "migration.latest": Record<string, never>
  "migration.undo": { migration_id: string }
  "import.references": { ids: string[], page_size?: number }
  "workflow.plan": { flow: Record<string, unknown>, entry_ids?: string[], all_entries?: string, selected_ids?: string[], selected_all?: boolean, desktop: string, concurrency: number }
  "workflow.agentPlan": { flow: Record<string, unknown>, inputs?: string[], output_dir: string }
  "workflow.agentStart": { plan_id: string }
  "workflow.start": { plan_id: string, confirm_overwrite?: boolean, name?: string }
  "workflow.cancel": { run_id: string, attempt: number }
  "workflow.retry": { run_id: string, attempt: number, execution_key: string, confirm_overwrite?: boolean }
  "workflow.replay": { run_id: string, after_seq?: number, limit?: number }
  "workflow.snapshot": { run_id: string }
  "workflow.list": Record<string, never>
  "workflow.open": { run_id: string, path: string, output_version: string, revision: number, viewport: Viewport, page?: number }
  "history.list": { area: string, offset?: number }
  "history.query": { area: string, batch?: string, cursor?: string, level?: "info" | "ok" | "warn" | "error", term?: string, node?: string, limit?: number }
}
