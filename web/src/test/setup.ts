import '@testing-library/jest-dom/vitest'
import { transferableAbortController } from 'node:util'

// jsdom replaces AbortController, while Node's intercepted fetch validates the
// native implementation. Keep the test realm aligned with the fetch runtime.
const nativeController = transferableAbortController()
Object.defineProperty(globalThis, 'AbortController', { configurable: true, value: nativeController.constructor })
Object.defineProperty(globalThis, 'AbortSignal', { configurable: true, value: nativeController.signal.constructor })
Object.defineProperty(window, 'AbortController', { configurable: true, value: nativeController.constructor })
Object.defineProperty(window, 'AbortSignal', { configurable: true, value: nativeController.signal.constructor })

Object.defineProperty(window, 'matchMedia', {
  configurable: true,
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }),
})

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

Object.defineProperty(globalThis, 'ResizeObserver', { configurable: true, value: ResizeObserverStub })
Object.defineProperty(window, 'ResizeObserver', { configurable: true, value: ResizeObserverStub })

const nativeGetComputedStyle = window.getComputedStyle.bind(window)
Object.defineProperty(window, 'getComputedStyle', {
  configurable: true,
  value: (element: Element) => nativeGetComputedStyle(element),
})
Object.defineProperty(globalThis, 'getComputedStyle', {
  configurable: true,
  value: window.getComputedStyle,
})
