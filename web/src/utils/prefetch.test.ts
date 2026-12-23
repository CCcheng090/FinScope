import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  prefetchRouteChunk,
  resetPrefetchStateForTests,
  routeLoaders,
  shouldSkipPrefetch,
} from './prefetch'

afterEach(() => {
  resetPrefetchStateForTests()
  vi.restoreAllMocks()
})

describe('route chunk prefetch', () => {
  it('skips prefetching under saveData or 2g/slow-2g connections', () => {
    expect(shouldSkipPrefetch({ connection: { saveData: true, effectiveType: '4g' } })).toBe(true)
    expect(shouldSkipPrefetch({ connection: { saveData: false, effectiveType: '2g' } })).toBe(true)
    expect(shouldSkipPrefetch({ connection: { saveData: false, effectiveType: 'slow-2g' } })).toBe(true)
    expect(shouldSkipPrefetch({ connection: { saveData: false, effectiveType: '4g' } })).toBe(false)
    expect(shouldSkipPrefetch({})).toBe(false)
  })

  it('prefetches static route modules only once without issuing any API fetch calls', () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const loaderSpy = vi
      .spyOn(routeLoaders, 'workbench')
      .mockResolvedValue({ WorkbenchPage: () => null } as never)

    prefetchRouteChunk('workbench', { immediate: true })
    prefetchRouteChunk('workbench', { immediate: true })

    expect(loaderSpy).toHaveBeenCalledTimes(1)
    expect(fetchSpy).not.toHaveBeenCalled()
  })
})
