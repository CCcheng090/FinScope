import { describe, expect, it } from 'vitest'
import config from '../playwright.config'

describe('Playwright local service configuration', () => {
  it('reuses already-running local API and Vite servers', () => {
    expect(Array.isArray(config.webServer)).toBe(true)
    const servers = config.webServer
    if (!Array.isArray(servers)) throw new Error('expected separate local web servers')

    expect(servers.map((server) => server.reuseExistingServer)).toEqual([true, true])
  })
})
