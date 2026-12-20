import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {test} from 'node:test'
import {groups, tools, plannedTools,toolDirectory} from '../renderer/workspace/tools.ts'

const checklist = readFileSync(new URL('../../docs/功能开发清单.md', import.meta.url), 'utf8')
const available = tools.filter(tool => !tool.layout)

test('可用工具和快捷入口在功能清单中有已完成记录', () => {
  const checked = checklist.split(/\r?\n/)
    .filter(line => /^\s*- \[[xX]\] /.test(line))
    .map(line => line.replace(/\*\*[A-E]\d\d /, '**'))
  for (const {name} of available) {
    assert.ok(checked.some(line => line.includes(`**${name}**`) || line.includes(`「${name}」`)),
      `请在 docs/功能开发清单.md 的已完成项中登记「${name}」`)
  }
})

test('功能总览按工具分类统计入口，多个入口可以共用一个需求编号', () => {
  const listed=toolDirectory(false,false).items.filter(tool=>!tool.layout)
  const rows = checklist.split(/\r?\n/).filter(line => line.startsWith('| ')).map(
    line => line.split('|').slice(1, -1).map(cell => cell.trim().replaceAll('**', '')))
  for (const group of groups) {
    const title = group === '工作流' ? '工作流与自动化' : group
    const row = rows.find(([label]) => label === `[${title}](#${title})`)
    const count = entries => String(entries.filter(tool => tool.group === group).length)
    assert.deepEqual(row?.slice(1, 3), [count(listed), count(plannedTools)], `请更新「${title}」入口数`)
  }
  const requirements = new Set(plannedTools.map(tool => tool.task))
  assert.deepEqual(rows.find(([label]) => label === '合计')?.slice(1),
    [String(listed.length), String(plannedTools.length), `${requirements.size} 项需求`])
})
