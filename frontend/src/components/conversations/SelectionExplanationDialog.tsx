'use client'

import { useCallback, useEffect, useState } from 'react'
import { Copy, Loader2, RotateCcw } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { conversationsApi } from '@/lib/api/conversations'
import { useTranslation } from '@/lib/hooks/use-translation'

interface SelectionExplanationDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  sessionId: string
  selection: string
  message?: string
}

type ExplanationState =
  | { status: 'loading' }
  | { status: 'ready'; answer: string }
  | { status: 'error' }

export function SelectionExplanationDialog({
  open,
  onOpenChange,
  sessionId,
  selection,
  message,
}: SelectionExplanationDialogProps) {
  const { t } = useTranslation()
  const [state, setState] = useState<ExplanationState>({ status: 'loading' })

  const load = useCallback(async () => {
    setState({ status: 'loading' })
    try {
      const data = await conversationsApi.explainSelection(sessionId, {
        selection,
        message,
      })
      setState({ status: 'ready', answer: data.answer })
    } catch {
      setState({ status: 'error' })
    }
  }, [sessionId, selection, message])

  useEffect(() => {
    void load()
  }, [load])

  const handleCopy = async () => {
    if (state.status !== 'ready') return
    try {
      await navigator.clipboard.writeText(state.answer)
      toast.success(t('common.copyToClipboard'))
    } catch {
      toast.error(t('common.error'))
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-[640px]">
        <DialogHeader>
          <DialogTitle>{t('chat.selectionExplanation')}</DialogTitle>
          <DialogDescription className="sr-only">
            {t('chat.explainingSelection')}
          </DialogDescription>
        </DialogHeader>

        <blockquote className="border-l-2 border-teal pl-3 text-sm text-muted-foreground">
          {selection}
        </blockquote>

        {state.status === 'loading' && (
          <p
            className="flex items-center gap-2 text-sm text-muted-foreground"
            role="status"
          >
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('chat.explainingSelection')}
          </p>
        )}

        {state.status === 'error' && (
          <div className="space-y-3">
            <p className="text-sm text-destructive">{t('common.error')}</p>
            <Button variant="outline" size="sm" onClick={() => void load()}>
              <RotateCcw className="mr-1 h-3.5 w-3.5" />
              {t('common.retry')}
            </Button>
          </div>
        )}

        {state.status === 'ready' && (
          <div className="text-sm">
            <MarkdownRenderer>{state.answer}</MarkdownRenderer>
          </div>
        )}

        <DialogFooter>
          <Button
            variant="outline"
            onClick={handleCopy}
            disabled={state.status !== 'ready'}
          >
            <Copy className="mr-1 h-4 w-4" />
            {t('common.copyToClipboard')}
          </Button>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {t('common.close')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
