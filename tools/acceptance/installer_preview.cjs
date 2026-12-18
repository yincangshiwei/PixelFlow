// node tools/acceptance/installer_preview.cjs [截图目录]，默认使用 Edge，PF_BROWSER=chrome 可切换到 Chrome。
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { createRequire } = require('node:module')
const root = path.resolve(__dirname, '../..')
const { chromium } = createRequire(path.join(root, 'desktop/package.json'))('playwright-core')
const output = process.argv[2]
const standalone = process.argv.includes('--standalone')

async function check(page) {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()) })
  page.on('request', req => {
    if (/^https?:/.test(req.url()) || (standalone && req.url().startsWith('file:') && req.resourceType() !== 'document'))
      errors.push(req.url())
  })
  page.setDefaultTimeout(12000)
  const q = selector => page.locator(selector)
  const click = selector => q(selector).click()
  const step = name => q(`#window[data-step="${name}"]`).waitFor()
  async function selectTheme(theme) {
    await click(`button[data-theme="${theme}"]`)
    await q(`html[data-theme="${theme}"]`).waitFor()
  }
  async function capture(name, target = page) {
    if (output && output !== '--standalone') await target.screenshot({path: path.join(output, name + '.png'), animations: 'disabled'})
  }
  async function layout(name) {
    await page.evaluate(async () => {
      await document.fonts.ready
      await Promise.all([...document.images].filter(img => img.src).map(img => img.decode()))
    })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    assert.ok(overflow <= 1, name + ' 横向溢出 ' + overflow + 'px')
    await capture(name)
  }
  async function blocked() {
    if (await q('#primary').isEnabled()) await click('#primary')
    assert.equal(await q('#window').getAttribute('data-step'), 'home')
  }

  const file = standalone ? 'dist/installer-preview/PixelFlow.html' : 'docs/installer/index.html'
  await page.goto(pathToFileURL(path.join(root, file)).href)
  for (const [theme, mode] of [['a', 'install'], ['b', 'update'], ['c', 'uninstall']]) {
    await click('button[data-mode="install"]')
    await selectTheme(theme)
    await step('home')
    assert.ok(await q('#desktop').isVisible() && await q('#desktop').isChecked())
    assert.ok(!await q('#menu').isVisible())
    await layout(theme)
    await capture(theme + '-window', q('#window'))
    await page.setViewportSize({width: 390, height: 844})
    await layout(theme + '-mobile')
    await click('#custom')
    await q('#path').waitFor()
    await layout(theme + '-mobile-custom')
    await page.setViewportSize({width: 1280, height: 800})
    await layout(theme + '-custom')
    if (mode === 'install') {
      await click('#browse')
      await click('#locations button:nth-child(2)')
      assert.equal(await q('#path').inputValue(), 'D:\\Apps\\PixelFlow Desktop')
      for (const id of ['desktop', 'menu']) {
        const box = q('#' + id)
        const checked = await box.isChecked()
        await box.setChecked(!checked)
        await box.setChecked(checked)
      }
      for (const value of ['', 'relative', 'D:\\..\\PixelFlow Desktop', 'D:\\CON\\PixelFlow Desktop', 'D:\\Apps', 'D:\\']) {
        await q('#path').fill(value)
        await blocked()
      }
      await q('#path').fill('H:\\软件\\PixelFlow Desktop')
      await q('#desktop').uncheck()
      await selectTheme('c')
      assert.equal(await q('#desktop').isChecked(), false)
      await selectTheme('a')
      await q('#agree').uncheck()
      await blocked()
      await q('#agree').check()
      await click('#license')
      const license = q('dialog[open]')
      await license.waitFor()
      const normalized = text => text.trim().replace(/\r\n?/g, '\n')
      assert.equal(normalized(await q('#licenseText').textContent()),
        normalized(readFileSync(path.join(root, 'LICENSE'), 'utf8')))
      await page.keyboard.press('Escape')
      await license.waitFor({state: 'hidden'})
      await click('#minimize')
      await click('#restore')
      assert.equal(await q('#path').inputValue(), 'H:\\软件\\PixelFlow Desktop')
      await click('#primary')
      await step('progress')
      assert.doesNotMatch(await q('#stages').textContent(), /桌面及开始菜单/)
      assert.match(await q('#stages').textContent(), /创建开始菜单快捷方式/)
      await click('#close')
      await click('#resume')
      await click('#close')
      await click('#abort')
      await step('home')
      await click('#fault')
      await click('#primary')
      await step('error')
      await capture('error')
    } else {
      await click(`button[data-mode="${mode}"]`)
      await step('home')
      assert.match(await q('#window').innerText(), /保留/)
      if (mode === 'update') {
        assert.ok(!await q('#desktop').isChecked() && await q('#updateMenu').isChecked())
        await q('#desktop').check()
      }
      await capture(mode)
    }
    await click('#primary')
    await step('progress')
    if (mode === 'install') {
      await page.waitForFunction(() => document.querySelector('#window progress')?.position > 0.2)
      const position = () => q('#window progress').evaluate(el => el.position)
      const before = await position()
      await selectTheme('b')
      assert.ok(await position() >= before, '切换主题后进度回退')
      await selectTheme('a')
      await page.waitForFunction(n => document.querySelector('#window progress')?.position > n, before)
      await capture('progress')
    }
    await step('success')
    await capture(mode === 'install' ? 'success' : mode + '-success')
    await click('#primary')
    await q('#restore').waitFor()
    await click('#restore')
    await step('home')
    await click('#reset')
    await step('home')
    console.log('✓', theme, mode)
  }
  assert.deepEqual(errors, [])
}

async function run() {
  const browser = await chromium.launch({channel: process.env.PF_BROWSER || 'msedge', headless: true})
  try {
    const page = await browser.newPage({offline: true, viewport: {width: 1280, height: 800}})
    await check(page)
  } finally {
    await browser.close()
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
