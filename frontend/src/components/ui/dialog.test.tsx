import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { Dialog, DialogContent, DialogTitle } from './dialog'

// useTranslation is mocked globally in setup.ts

function renderDialog(className?: string): HTMLElement {
  render(
    <Dialog open>
      <DialogContent className={className}>
        <DialogTitle>Dialog</DialogTitle>
        content
      </DialogContent>
    </Dialog>
  )
  const content = document.querySelector('[data-slot="dialog-content"]')
  if (!(content instanceof HTMLElement)) throw new Error('dialog content not rendered')
  return content
}

// The shell's width carries the viewport margin on purpose: a caller that
// passes its own max-w-* widens the dialog but can never make it sit flush
// against the window edges again. Regression: w-full let tailwind-merge drop
// max-w-[calc(100%-2rem)], so wide dialogs lost their gutter.
describe('DialogContent', () => {
  it('keeps the viewport-bounded width by default', () => {
    const content = renderDialog()
    expect(content.className).toContain('w-[calc(100%-2rem)]')
    expect(content.className).not.toContain('w-full')
  })

  it('keeps the viewport-bounded width when the caller asks for a wider dialog', () => {
    const content = renderDialog('max-w-5xl')
    expect(content.className).toContain('w-[calc(100%-2rem)]')
    expect(content.className).toContain('max-w-5xl')
  })

  it('still caps the width when the caller overrides it', () => {
    const content = renderDialog('w-full')
    expect(content.className).toContain('w-full')
    expect(content.className).toContain('max-w-[calc(100%-2rem)]')
  })

  it('inherits wrap-anywhere so long tokens break instead of clipping', () => {
    const content = renderDialog('max-w-5xl')
    expect(content.className).toContain('wrap-anywhere')
    expect(content.className).toContain('overflow-x-hidden')
  })
})
