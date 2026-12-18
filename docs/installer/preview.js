// 离线演示。所有场景共用一个窗口，不访问真实磁盘或系统安装记录。
'use strict'
const $ = selector => document.querySelector(selector)
const frame = $('#window')
const pathInput = $('#path')
const primary = $('#primary')
const secondary = $('#secondary')
const fault = $('#fault')
const progress = $('progress')
const stopDialog = $('#stop')
const modes = {
  install: {
    name: '安装', action: '立即安装', success: '安装完成',
    description: 'PixelFlow 已就绪。现在就可以导入第一批图片。',
    stages: ['校验安装包', '解压桌面应用', '部署图像处理引擎', '保存安装信息']
  },
  update: {
    name: '升级', action: '立即升级', success: '升级完成',
    description: '已升级到 2.0.0-rc.1，原有设置和模型已保留。',
    stages: ['检查当前版本', '解压新版本', '校验程序文件', '切换到新版本']
  },
  uninstall: {
    name: '卸载', action: '确认卸载', success: '已卸载 PixelFlow',
    description: '工作区、模型和运行环境仍保留在原安装目录中。',
    stages: ['检查程序占用', '核对文件清单', '移除程序文件', '移除快捷方式和安装记录']
  }
}
let mode = 'install'
let step = 'home'
let timer
let minimized = false
let failNext = false

// 只改变主题，保持正在编辑的路径、模拟进度和窗口状态。
const themes = [...document.querySelectorAll('nav button')]
function selectTheme(button) {
  for (const item of themes) item.setAttribute('aria-pressed', item === button)
  document.documentElement.dataset.theme = button.dataset.theme
  $('#hero').src = button.querySelector('img').src
}
for (const item of themes) item.onclick = () => selectTheme(item)
const scenarios = [...document.querySelectorAll('button[data-mode]')]
for (const item of scenarios) item.onclick = () => reset(item.dataset.mode)

function reset(nextMode) {
  mode = nextMode
  frame.dataset.mode = mode
  for (const item of scenarios) item.setAttribute('aria-pressed', item.dataset.mode === mode)
  pathInput.value = pathInput.defaultValue
  for (const box of document.querySelectorAll('input[type=checkbox]')) box.checked = box.defaultChecked
  if (mode === 'update') $('#desktop').checked = false // 旧安装器只登记开始菜单。
  setExpanded(false)
  setFault(false)
  show('home')
  restoreWindow()
}
$('#reset').onclick = () => reset(mode)

const drives = { H: '286 GB', D: '93.4 GB', C: '28.6 GB' }
const directories = [pathInput.defaultValue, 'D:\\Apps\\PixelFlow Desktop', 'C:\\Users\\Demo\\AppData\\Local\\Programs\\PixelFlow Desktop']
function validatePath() {
  const value = pathInput.value
  const parts = value.slice(3).split('\\')
  const invalid = !/^[A-Za-z]:\\/.test(value) || parts.at(-1).toLowerCase() !== 'pixelflow desktop' || parts.some(part =>
    !part || /[<>:"/|?*\x00-\x1f]|[ .]$/.test(part) || /^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(part))
  $('#pathError').textContent = invalid ? '请输入完整的本地目录，例如 D:\\Apps\\PixelFlow Desktop' : ''
  pathInput.setAttribute('aria-invalid', invalid)
  const space = drives[value[0]?.toUpperCase()]
  $('#space').textContent = invalid ? '' : '需要约 442 MB　·　' + (space ? '可用 ' + space : '可用空间待检查')
  $('#currentPath').textContent = $('#options').hidden ? value : ''
  $('#currentPath').title = value
  primary.disabled = invalid || !$('#agree').checked
  $('#custom').disabled = invalid
}
function setExpanded(open) {
  frame.classList.toggle('expanded', open)
  $('#custom').setAttribute('aria-expanded', open)
  $('#custom span').textContent = open ? '收起' : '自定义安装'
  $('#options').hidden = !open
  validatePath()
}
pathInput.oninput = validatePath
$('#agree').onchange = validatePath
$('#custom').onclick = () => setExpanded($('#options').hidden)
$('#browse').onclick = () => $('#picker').showModal()
for (const dir of directories) {
  const button = document.createElement('button')
  button.textContent = dir
  button.onclick = () => {
    pathInput.value = dir
    validatePath()
    $('#picker').close()
    pathInput.focus()
  }
  $('#locations').append(button)
}
function openTerms() {
  $('#terms').showModal()
  $('#licenseText').scrollTop = 0
}
$('#license').onclick = $('#about').onclick = openTerms

function show(next) {
  clearInterval(timer)
  step = next
  frame.dataset.step = step
  const home = step === 'home'
  const initial = home && mode === 'install'
  const busy = step === 'progress'
  const error = step === 'error'
  const done = step === 'success'
  const config = modes[mode]
  frame.classList.toggle('expanded', initial && !$('#options').hidden)
  $('#installHome').hidden = !initial
  $('#maintenance').hidden = !home || initial
  $('#agreement').hidden = !home || mode === 'uninstall'
  $('#consent').hidden = !initial
  $('#updateChoices').hidden = initial
  $('#location').hidden = !home
  $('#custom').hidden = !initial
  $('#progressView').hidden = !busy
  $('#result').hidden = !(error || done)
  primary.hidden = busy
  primary.disabled = false
  secondary.hidden = initial
  secondary.disabled = false
  fault.disabled = !home || minimized
  if (home) {
    $('#primary span').textContent = config.action
    if (initial) validatePath()
    else {
      const update = mode === 'update'
      $('#modeTitle').textContent = update ? '发现新版本' : '卸载 PixelFlow？'
      $('#versions').hidden = !update
      $('#details').textContent = update
        ? '新增工作流模板库和常用工具分组。请先退出工作台，将在原位置升级。'
        : '请先退出工作台。将移除所有已安装的桌面版本和对应的快捷方式。'
      secondary.textContent = '取消'
    }
  } else if (busy) {
    $('#progressTitle').textContent = '正在' + config.name + ' PixelFlow'
    secondary.textContent = '取消' + config.name
  } else {
    $('#resultIcon').setAttribute('href', error ? '#warning' : '#check')
    $('#resultTitle').textContent = error ? config.name + '未完成' : config.success
    $('#resultText').textContent = error ? '程序文件正在使用中。请关闭 PixelFlow 后重试，工作区和模型会保留。' : config.description
    $('#primary span').textContent = error ? '重试' : mode === 'uninstall' ? '完成' : '立即体验'
    secondary.textContent = error ? '返回' : '稍后启动'
    secondary.hidden = done && mode === 'uninstall'
  }
  if (minimized) updateShelf()
}

function setFault(active) {
  failNext = active
  fault.setAttribute('aria-pressed', active)
  $('#fault span').textContent = active ? '将模拟失败' : '模拟失败'
  fault.title = active ? '下次操作将模拟文件占用，重试后可继续' : '演示文件被占用时的恢复流程'
}
fault.onclick = () => setFault(!failNext)

function start() {
  show('progress')
  const stages = [...modes[mode].stages]
  if (mode === 'install') {
    const shortcuts = []
    if ($('#desktop').checked) shortcuts.push('桌面')
    if ($('#menu').checked) shortcuts.push('开始菜单')
    if (shortcuts.length) stages[3] = '创建' + shortcuts.join('及') + '快捷方式'
  }
  const rows = stages.map(name => {
    const item = document.createElement('li')
    item.textContent = name
    return item
  })
  $('#stages').replaceChildren(...rows)
  let previous = -1
  function render(value) {
    progress.value = value
    $('#percent').textContent = value + '%'
    const index = value < 14 ? 0 : value < 55 ? 1 : value < 90 ? 2 : 3
    if (index === previous) return
    previous = index
    $('#task').textContent = stages[index] + '…'
    rows.forEach((row, i) => row.className = i < index ? 'done' : i === index ? 'current' : '')
    // 最后一步模拟提交安装状态，不再提供中途取消。
    secondary.disabled = $('#close').disabled = index === 3
  }
  render(0)
  timer = setInterval(() => {
    if (stopDialog.open) return
    if (failNext && progress.value >= 36) {
      setFault(false)
      show('error')
      return
    }
    if (progress.value === 100) {
      $('#close').disabled = false
      show('success')
      return
    }
    render(progress.value + 2)
    if (minimized) updateShelf()
  }, 95)
}

function updateShelf() {
  const label = step === 'progress' ? modes[mode].name + '中 · ' + progress.value + '%'
    : step === 'success' ? modes[mode].success : step === 'error' ? modes[mode].name + '未完成' : '窗口已最小化'
  $('#shelfText').textContent = label
  $('#restore span').textContent = '恢复窗口'
}
function hideWindow(minimize, message) {
  minimized = minimize
  frame.hidden = true
  $('#shelf').hidden = false
  fault.disabled = true
  if (minimize) updateShelf()
  else {
    $('#shelfText').textContent = message
    $('#restore span').textContent = '重新预览'
  }
  $('#restore').focus()
}
function restoreWindow() {
  minimized = false
  frame.hidden = false
  $('#shelf').hidden = true
  fault.disabled = step !== 'home'
  $('#close').disabled = step === 'progress' && progress.value >= 90
}
function closeWindow() {
  if (step !== 'progress') {
    hideWindow(false, '已关闭安装器预览')
    return
  }
  if (progress.value >= 90) return
  const name = modes[mode].name
  $('#stopTitle').textContent = '确定取消' + name + '？'
  $('#stopText').textContent = '取消后将返回上一步，保留当前选择。'
  $('#abort').textContent = '取消' + name
  $('#resume').textContent = '继续' + name
  stopDialog.returnValue = ''
  stopDialog.showModal()
}
stopDialog.onclose = () => {
  if (stopDialog.returnValue === 'abort') {
    setFault(false)
    show('home')
  }
}
$('#minimize').onclick = () => hideWindow(true)
$('#restore').onclick = () => minimized ? restoreWindow() : reset(mode)
$('#close').onclick = closeWindow
secondary.onclick = () => step === 'error' ? show('home') : closeWindow()
primary.onclick = () => {
  if (step === 'success') {
    hideWindow(false, mode === 'uninstall' ? '卸载演示已结束' : '启动演示已完成，实际工作台未打开。')
  } else if (step === 'home' || step === 'error') start()
}

selectTheme(themes.find(button => '#' + button.dataset.theme === location.hash) || themes[1])
reset('install')
