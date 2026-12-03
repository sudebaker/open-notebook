'use client'

import { ReactNode } from 'react'
import { X } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

interface WorkspacePanelProps {
  id: string
  open: boolean
  side: 'left' | 'right'
  title: string
  count: number
  onClose: () => void
  children: ReactNode
}

/**
 * A notebook side panel as an accessible drawer over the chat.
 *
 * The chat keeps its width: the drawer is positioned over it instead of
 * taking part in the layout. Radix Dialog supplies the focus trap, Escape,
 * backdrop click and focus restoration.
 */
export function WorkspacePanel({
  id,
  open,
  side,
  title,
  count,
  onClose,
  children,
}: WorkspacePanelProps) {
  const { t } = useTranslation()

  return (
    <Dialog
      modal={false}
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DialogContent
        id={id}
        showCloseButton={false}
        showOverlay={false}
        className={cn(
          'flex h-dvh max-h-dvh w-[380px] max-w-[90vw] flex-col gap-0 overflow-x-hidden overflow-y-hidden rounded-none border-y-0 p-0',
          side === 'left'
            ? 'left-0 top-0 translate-x-0 translate-y-0 border-r'
            : 'left-auto right-0 top-0 translate-x-0 translate-y-0 border-l'
        )}
      >
        <div className="flex h-12 shrink-0 items-center justify-between border-b px-4">
          <div className="flex min-w-0 items-center gap-2">
            <DialogTitle className="truncate text-sm font-semibold">
              {title}
            </DialogTitle>
            <Badge variant="secondary">{count}</Badge>
          </div>
          <DialogClose asChild>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t('common.close')}
            >
              <X className="h-4 w-4" />
            </Button>
          </DialogClose>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
      </DialogContent>
    </Dialog>
  )
}
