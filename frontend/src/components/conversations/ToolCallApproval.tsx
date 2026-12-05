'use client'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { AlertTriangle, Check, Loader2, X } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { ConversationToolCall } from '@/lib/types/api'

interface ToolCallApprovalProps {
  toolCall: ConversationToolCall
  onDecision: (callId: string, approved: boolean) => void
  isPending?: boolean
}

function formatArguments(args: Record<string, unknown>) {
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return String(args)
  }
}

export function ToolCallApproval({
  toolCall,
  onDecision,
  isPending = false,
}: ToolCallApprovalProps) {
  const { t } = useTranslation()

  return (
    <div className="border-t bg-warn-tint/40 px-4 py-3 space-y-2" role="alert">
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-warn" />
        <p className="text-sm font-medium">{t('chat.mcpApprovalTitle')}</p>
        <Badge variant="secondary" className="font-mono text-[11px]">
          {toolCall.tool}
        </Badge>
        <Badge variant="outline" className="text-[10px]">
          {toolCall.status === 'running'
            ? t('chat.toolRunning')
            : toolCall.status === 'rejected'
              ? t('chat.toolRejected')
              : toolCall.status}
        </Badge>
      </div>
      <p className="text-xs text-muted-foreground">{t('chat.mcpApprovalDesc')}</p>
      <pre className="max-h-40 overflow-auto rounded-md border bg-card p-2 text-[11px]">
        {formatArguments(toolCall.arguments)}
      </pre>
      <div className="flex gap-2 justify-end">
        <Button
          variant="outline"
          size="sm"
          onClick={() => onDecision(toolCall.id, false)}
          disabled={isPending}
        >
          {isPending ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <X className="h-3.5 w-3.5" />
          )}
          {t('chat.rejectTool')}
        </Button>
        <Button
          size="sm"
          onClick={() => onDecision(toolCall.id, true)}
          disabled={isPending}
        >
          {isPending ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Check className="h-3.5 w-3.5" />
          )}
          {t('chat.approveTool')}
        </Button>
      </div>
    </div>
  )
}
