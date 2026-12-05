/* eslint-disable @typescript-eslint/no-explicit-any */
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { usePathname } from 'next/navigation'
import { AppSidebar } from './AppSidebar'
import { useAuthStore } from '@/lib/stores/auth-store'
import { useSidebarStore } from '@/lib/stores/sidebar-store'

// Mock Tooltip components to avoid Radix UI async issues in tests
vi.mock('@/components/ui/tooltip', () => ({
  TooltipProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  Tooltip: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

describe('AppSidebar', () => {
  beforeEach(() => {
    useAuthStore.setState({
      user: { id: 'user:1', username: 'alice', role: 'member', status: 'active' },
    })
  })

  afterEach(() => {
    vi.mocked(usePathname).mockReturnValue('')
  })

  it('highlights only Models (not Settings) on the Models page', () => {
    vi.mocked(usePathname).mockReturnValue('/settings/models')

    const { container } = render(<AppSidebar />)

    const modelsButton = container.querySelector('a[href="/settings/models"] button')
    const settingsButton = container.querySelector('a[href="/settings"] button')

    expect(modelsButton?.className).toContain('font-semibold')
    expect(settingsButton?.className).toContain('font-medium')
    expect(settingsButton?.className).not.toContain('font-semibold')
  })

  it('renders correctly when expanded', () => {
    render(<AppSidebar />)

    // With mocked t() returning keys, check for translation key strings
    expect(screen.getByText('common.appName')).toBeDefined()
    expect(screen.getByText('navigation.sources')).toBeDefined()
    expect(screen.getByText('navigation.notebooks')).toBeDefined()
    expect(screen.getByText('navigation.chat')).toBeDefined()
    expect(screen.getByText('navigation.askAndSearch')).toBeDefined()
  })

  it('uses consistent spacing for expanded footer actions', () => {
    render(<AppSidebar />)

    const themeButton = screen.getByText('common.theme').closest('button')
    const languageButton = screen.getByText('common.language').closest('button')
    const accountButton = screen.getByRole('button', { name: 'auth.account' })

    expect(themeButton?.className.split(/\s+/)).toContain('px-3')

    for (const button of [themeButton, languageButton, accountButton]) {
      expect(button?.className.split(/\s+/)).toContain('gap-2')
    }

    expect(themeButton?.querySelector(':scope > span.relative.size-4')).not.toBeNull()
    expect(accountButton.className.split(/\s+/)).not.toContain('gap-3')
  })

  it('toggles collapse state when clicking handle', () => {
    const toggleCollapse = vi.fn()
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: false,
      toggleCollapse,
    } as any)

    render(<AppSidebar />)

    fireEvent.click(screen.getByTestId('sidebar-toggle'))

    expect(toggleCollapse).toHaveBeenCalled()
  })

  it('shows collapsed view when isCollapsed is true', () => {
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: true,
      toggleCollapse: vi.fn(),
    } as any)

    render(<AppSidebar />)

    // In collapsed mode, app name shouldn't be visible (as text)
    expect(screen.queryByText('common.appName')).toBeNull()
  })

  it('opens the account menu from the collapsed sidebar', async () => {
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: true,
      toggleCollapse: vi.fn(),
    } as any)

    render(<AppSidebar />)

    const trigger = screen.getByRole('button', { name: 'auth.account' })
    trigger.focus()
    fireEvent.keyDown(trigger, { key: 'Enter' })
    fireEvent.click(await screen.findByText('auth.changePassword'))

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('keeps the account menu reachable when the sidebar is shorter than its content', async () => {
    render(<AppSidebar />)

    const nav = document.querySelector('.app-sidebar nav')
    const accountButton = screen.getByRole('button', { name: 'auth.account' })

    accountButton.focus()
    fireEvent.keyDown(accountButton, { key: 'Enter' })
    expect(await screen.findByText('common.signOut')).toBeInTheDocument()

    // jsdom cannot lay out the flex column, so pin the contract that keeps
    // the footer on screen: the nav shrinks and scrolls, the footer does not.
    expect(nav?.className.split(/\s+/)).toContain('min-h-0')
    expect(nav?.className.split(/\s+/)).toContain('overflow-y-auto')
    expect(accountButton.parentElement?.className.split(/\s+/)).toContain('shrink-0')
  })

  it('renders fully expanded without the collapse handle in the mobile drawer', () => {
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: true,
      toggleCollapse: vi.fn(),
    } as any)

    render(<AppSidebar variant="drawer" />)

    expect(screen.getByText('common.appName')).toBeDefined()
    expect(screen.queryByTestId('sidebar-toggle')).toBeNull()
  })
})
