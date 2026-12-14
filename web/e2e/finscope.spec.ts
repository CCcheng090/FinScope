import { expect, test } from '@playwright/test'

test('initial load, navigation, and reload keep the browser API read-only', async ({ page }) => {
  const methods: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith('/api/v1/')) methods.push(request.method())
  })

  await page.goto('/')
  await expect(page.getByRole('heading', { name: '全市场个股筛选' })).toBeVisible()
  await expect(page.getByText('硬风险核查未覆盖').first()).toBeVisible()

  await page.getByRole('link', { name: /通富微电 002156\.SZ/ }).click()
  await expect(page.getByRole('heading', { name: '通富微电' })).toBeVisible()
  await page.reload()
  await expect(page.getByText('数据状态与来源审计')).toBeVisible()

  expect(methods).not.toContain('POST')
  expect(methods.length).toBeGreaterThan(0)
  expect(methods.every((method) => method === 'GET')).toBe(true)
})

test('desktop candidate metrics keep four readable columns', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/candidates')

  const cards = page.locator('.overview-metrics .metric-card')
  await expect(cards).toHaveCount(4)
  const firstCard = await cards.first().boundingBox()
  expect(firstCard).not.toBeNull()
  expect(firstCard?.width ?? 0).toBeGreaterThan(250)
})

test.describe('narrow research workstation', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('keeps a stock code and qualified risk wording readable', async ({ page }) => {
    await page.goto('/workbench/600519.SH')
    const code = page.getByLabel('当前股票研究工作台').getByText('600519.SH', { exact: true }).last()
    await expect(code).toHaveText('600519.SH')
    await expect(page.getByText(/数据缺失不代表无风险/)).toBeVisible()

    const box = await code.boundingBox()
    expect(box).not.toBeNull()
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(390)
  })
})

test('cache scan POST is dispatched only after the explicit action click', async ({ page }) => {
  const posts: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && new URL(request.url()).pathname.startsWith('/api/v1/')) posts.push(new URL(request.url()).pathname)
  })

  await page.goto('/operations')
  await expect(page.getByRole('heading', { name: '手动缓存扫描' })).toBeVisible()
  expect(posts).toEqual([])

  const responsePromise = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/v1/scans/cache' && response.request().method() === 'POST')
  await page.getByRole('button', { name: '手动运行缓存扫描' }).click()
  expect((await responsePromise).status()).toBe(200)
  expect(posts).toEqual(['/api/v1/scans/cache'])
})

test('工作台专注日K线展示且仅在用户显式点击刷新图标时触发单股缓存刷新', async ({ page }) => {
  const posts: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (request.method() === 'POST') posts.push(url.pathname)
  })

  await page.goto('/workbench/002156.SZ')
  await expect(page.getByLabel('专业 K 线图')).toBeVisible()
  await expect(page.getByRole('radio', { name: '分时' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '强制刷新数据' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '刷新单股缓存' })).toBeVisible()
  expect(posts).toEqual([])
})
