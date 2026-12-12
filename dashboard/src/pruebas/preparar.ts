import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

window.matchMedia = (query: string) => new class extends EventTarget implements MediaQueryList {
  media = query
  matches = query === '(min-width: 992px)'
  onchange = null
  addListener() {}
  removeListener() {}
}()

afterEach(() => {
  cleanup()
})
