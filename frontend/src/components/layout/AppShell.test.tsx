import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'

import { AppShell } from './AppShell'

vi.mock('./AppSidebar', () => ({
  AppSidebar: ({ variant = 'desktop' }: { variant?: string }) => (
    <div data-testid={`sidebar-${variant}`}>sidebar</div>
  ),
}))

vi.mock('./SetupBanner', () => ({
  SetupBanner: () => null,
}))

describe('AppShell', () => {
  it('opens the mobile drawer from the menu button and closes it on backdrop', () => {
    render(
      <AppShell>
        <div>content</div>
      </AppShell>
    )

    expect(screen.getByTestId('sidebar-desktop')).toBeDefined()
    expect(screen.queryByTestId('mobile-sidebar-drawer')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'common.openMenu' }))

    const drawer = screen.getByTestId('mobile-sidebar-drawer')
    expect(drawer).toBeDefined()
    expect(screen.getByTestId('sidebar-drawer')).toBeDefined()

    fireEvent.click(drawer.firstElementChild as Element)

    expect(screen.queryByTestId('mobile-sidebar-drawer')).toBeNull()
  })

  it('closes the mobile drawer on Escape', () => {
    render(
      <AppShell>
        <div>content</div>
      </AppShell>
    )

    fireEvent.click(screen.getByRole('button', { name: 'common.openMenu' }))
    expect(screen.getByTestId('mobile-sidebar-drawer')).toBeDefined()

    fireEvent.keyDown(document, { key: 'Escape' })

    expect(screen.queryByTestId('mobile-sidebar-drawer')).toBeNull()
  })

  it('contains absolutely positioned page content', () => {
    render(
      <AppShell>
        <div>content</div>
      </AppShell>
    )

    // Radix Select renders a hidden native <select> with position: absolute.
    // Without a positioned page container those 1px controls resolve against
    // the initial containing block at their flow offset and inflate the
    // document, adding a second (window) scrollbar beside the page scroller.
    expect(screen.getByRole('main').className).toContain('relative')
  })
})
