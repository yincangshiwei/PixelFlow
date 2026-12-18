// 共享请求结构以 requests.json 为准。CI 用 --check 检查生成文件。
import { readFileSync, writeFileSync } from 'node:fs'

const spec = JSON.parse(readFileSync(new URL('./requests.json', import.meta.url), 'utf8'))
const target = new URL('./requests.mts', import.meta.url)
const aliases = {object: 'Record<string, unknown>', nonnegative: 'number', version: '1'}
function fieldType(kind) {
  return Array.isArray(kind) ? kind.map(k => JSON.stringify(k)).join(' | ') : aliases[kind] ?? kind
}
function fields(schema) {
  const pairs = Object.entries(schema).map(([name, kind]) => name + ': ' + fieldType(kind))
  return pairs.length ? '{ ' + pairs.join(', ') + ' }' : 'Record<string, never>'
}

const lines = [
  '// 由 node contracts/generate.mjs 生成，勿手改。',
  'export const protocolVersion = ' + spec.protocol_version,
  'export const maxBytes = ' + spec.max_bytes,
  ...Object.entries(spec.types).map(([name, schema]) => 'export type ' + name + ' = ' + fields(schema)),
  'export interface Requests {',
  ...Object.entries(spec.methods).map(([name, schema]) => '  ' + JSON.stringify(name) + ': ' + fields(schema)),
  '}', ''
]
const source = lines.join('\n')
if (process.argv.includes('--check')) {
  if (readFileSync(target, 'utf8').replaceAll('\r\n', '\n') !== source)
    throw Error('契约有改动，请执行 node contracts/generate.mjs')
} else {
  writeFileSync(target, source)
}
