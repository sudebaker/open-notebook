'use client'

import { RefObject, useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { MessageSquarePlus, Sparkles } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useTranslation } from '@/lib/hooks/use-translation'

interface SelectionToolbarProps {
  containerRef: RefObject<HTMLElement | null>
  onAsk: (text: string) => void
  onNewChat: (text: string) => void
}

interface Popover {
  text: string
  top: number
  left: number
  placement: 'above' | 'below'
}

/**
 * Floating toolbar for a text selection inside one assistant answer.
 *
 * It renders in a portal with `position: fixed` so the chat scroller cannot
 * clip it. The selection text is captured on mouse-up, so pressing a button
 * still works after the browser collapses the selection on mousedown.
 */
export function SelectionToolbar({
  containerRef,
  onAsk,
  onNewChat,
}: SelectionToolbarProps) {
  const { t } = useTranslation()
  const [popover, setPopover] = useState<Popover | null>(null)

  const clear = useCallback(() => {
    window.getSelection()?.removeAllRanges()
    setPopover(null)
  }, [])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    const update = () => {
      const selection = window.getSelection()
      if (!selection || selection.isCollapsed || selection.rangeCount === 0) {
        setPopover(null)
        return
      }
      const text = selection.toString().trim()
      if (!text) {
        setPopover(null)
        return
      }
      const range = selection.getRangeAt(0)
      if (!container.contains(range.commonAncestorContainer)) {
        setPopover(null)
        return
      }
      const rect = range.getBoundingClientRect()
      if (!rect.width && !rect.height) {
        setPopover(null)
        return
      }
      const placement = rect.top > 64 ? 'above' : 'below'
      setPopover({
        text,
        top: placement === 'above' ? rect.top - 8 : rect.bottom + 8,
        left: Math.min(
          Math.max(rect.left + rect.width / 2, 150),
          window.innerWidth - 150
        ),
        placement,
      })
    }

    const onMouseUp = () => window.setTimeout(update, 0)
    const onScroll = () => setPopover(null)
    const onSelectionChange = () => {
      if (window.getSelection()?.isCollapsed) setPopover(null)
    }

    container.addEventListener('mouseup', onMouseUp)
    document.addEventListener('scroll', onScroll, true)
    document.addEventListener('selectionchange', onSelectionChange)
    return () => {
      container.removeEventListener('mouseup', onMouseUp)
      document.removeEventListener('scroll', onScroll, true)
      document.removeEventListener('selectionchange', onSelectionChange)
    }
  }, [containerRef])

  if (!popover || typeof document === 'undefined') return null

  return createPortal(
    <div
      role="toolbar"
      aria-label={t('chat.selectionActions')}
      className="fixed z-50 flex items-center gap-1 rounded-lg border bg-popover p-1 shadow-pop"
      style={{
        top: popover.top,
        left: popover.left,
        transform:
          popover.placement === 'above'
            ? 'translate(-50%, -100%)'
            : 'translate(-50%, 0)',
      }}
    >
      <Button
        variant="ghost"
        size="sm"
        className="h-8 gap-1.5 px-2 text-xs"
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => {
          onAsk(popover.text)
          clear()
        }}
      >
        <Sparkles className="h-3.5 w-3.5 text-teal" />
        {t('chat.askAboutSelection')}
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="h-8 gap-1.5 px-2 text-xs"
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => {
          onNewChat(popover.text)
          clear()
        }}
      >
        <MessageSquarePlus className="h-3.5 w-3.5" />
        {t('chat.newChatFromSelection')}
      </Button>
    </div>,
    document.body
  )
}
