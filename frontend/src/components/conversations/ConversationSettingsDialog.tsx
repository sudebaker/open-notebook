'use client'

import { useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Checkbox } from '@/components/ui/checkbox'
import { Badge } from '@/components/ui/badge'
import { ListChecks, Loader2, Pin } from 'lucide-react'
import { toast } from 'sonner'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useMcpTools, useUpdateConversation } from '@/lib/hooks/use-conversations'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type { Conversation, ConversationMode } from '@/lib/types/api'

export interface PendingConversationSettings {
  system_prompt: string | null
  mcp_enabled: boolean
  mcp_tools: string[]
}

interface ConversationSettingsDialogProps {
  conversation: Conversation | null
  open: boolean
  onOpenChange: (open: boolean) => void
  mode?: ConversationMode
  pendingSettings?: PendingConversationSettings | null
  onSavePendingSettings?: (settings: PendingConversationSettings) => void
}

export function ConversationSettingsDialog({
  conversation,
  open,
  onOpenChange,
  mode = 'model',
  pendingSettings,
  onSavePendingSettings,
}: ConversationSettingsDialogProps) {
  const { t } = useTranslation()
  const update = useUpdateConversation(conversation?.id)
  const { data: mcpTools, isLoading: loadingTools } = useMcpTools(
    conversation?.id,
    open
  )
  const resolvedMode = conversation?.mode ?? mode

  const [title, setTitle] = useState(conversation?.title ?? '')
  const [folder, setFolder] = useState(conversation?.folder ?? '')
  const [pinned, setPinned] = useState(conversation?.pinned ?? false)
  const [systemPrompt, setSystemPrompt] = useState(
    conversation
      ? conversation.system_prompt ?? ''
      : pendingSettings?.system_prompt ?? ''
  )
  const [mcpEnabled, setMcpEnabled] = useState(
    conversation
      ? conversation.mcp_enabled
      : pendingSettings?.mcp_enabled ?? false
  )
  const [selectedTools, setSelectedTools] = useState<string[]>(
    conversation ? conversation.mcp_tools : pendingSettings?.mcp_tools ?? []
  )

  const handleSave = async () => {
    if (!conversation) {
      onSavePendingSettings?.({
        system_prompt: systemPrompt.trim() || null,
        mcp_enabled: mcpEnabled,
        mcp_tools: selectedTools,
      })
      toast.success(t('common.success'))
      onOpenChange(false)
      return
    }
    try {
      await update.mutateAsync({
        title: title.trim() || conversation.title,
        folder: folder.trim() || null,
        pinned,
        system_prompt: systemPrompt.trim() || null,
        mcp_enabled: mcpEnabled,
        mcp_tools: selectedTools,
      })
      toast.success(t('common.success'))
      onOpenChange(false)
    } catch (error) {
      const err = error as {
        response?: { data?: { detail?: string } }
        message?: string
      }
      toast.error(
        getApiErrorMessage(
          err.response?.data?.detail || err.message,
          (key) => t(key),
          'common.error'
        )
      )
    }
  }

  const toggleTool = (name: string, checked: boolean) => {
    setSelectedTools((prev) =>
      checked ? [...new Set([...prev, name])] : prev.filter((tool) => tool !== name)
    )
  }

  const allToolNames = (mcpTools?.tools ?? []).map((tool) => tool.name)
  const selectAllTools = () => {
    setMcpEnabled(true)
    setSelectedTools(allToolNames)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[520px] max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('chat.conversationSettings')}</DialogTitle>
          <DialogDescription>
            {resolvedMode === 'rag' ? t('chat.modeRag') : t('chat.modeModel')}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {conversation && (
            <>
              <div className="space-y-2">
                <Label htmlFor="conversation-title">{t('common.title')}</Label>
                <Input
                  id="conversation-title"
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="conversation-folder">{t('chat.folder')}</Label>
                <Input
                  id="conversation-folder"
                  value={folder}
                  onChange={(event) => setFolder(event.target.value)}
                  placeholder={t('chat.folder')}
                />
              </div>

              <label className="flex items-center gap-2 text-sm">
                <Checkbox
                  checked={pinned}
                  onCheckedChange={(checked) => setPinned(checked === true)}
                />
                <Pin className="h-3.5 w-3.5" />
                {pinned ? t('chat.unpin') : t('chat.pin')}
              </label>
            </>
          )}

          {resolvedMode !== 'rag' && (
            <>
              <div className="space-y-2">
                <Label htmlFor="conversation-system-prompt">
                  {t('chat.systemPrompt')}
                </Label>
                <Textarea
                  id="conversation-system-prompt"
                  value={systemPrompt}
                  onChange={(event) => setSystemPrompt(event.target.value)}
                  placeholder={t('chat.systemPromptPlaceholder')}
                  rows={3}
                />
              </div>

              <div className="space-y-2 rounded-lg border p-3">
                <div className="flex items-center justify-between gap-2">
                  <label className="flex items-center gap-2 text-sm font-medium">
                    <Checkbox
                      checked={mcpEnabled}
                      onCheckedChange={(checked) => setMcpEnabled(checked === true)}
                    />
                    {t('chat.mcpTools')}
                  </label>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 gap-1 text-xs"
                    onClick={selectAllTools}
                    disabled={loadingTools || allToolNames.length === 0}
                  >
                    <ListChecks className="h-3.5 w-3.5" />
                    {t('chat.selectAllTools')}
                  </Button>
                </div>

                {mcpEnabled && (
                  <div className="space-y-2">
                    {loadingTools ? (
                      <p className="flex items-center gap-2 text-xs text-muted-foreground">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        {t('common.loading')}
                      </p>
                    ) : (mcpTools?.tools.length ?? 0) === 0 ? (
                      <p className="text-xs text-muted-foreground">
                        {t('chat.noTools')}
                      </p>
                    ) : (
                      mcpTools?.tools.map((tool) => (
                        <label
                          key={tool.name}
                          className="flex items-start gap-2 text-xs"
                        >
                          <Checkbox
                            checked={selectedTools.includes(tool.name)}
                            onCheckedChange={(checked) =>
                              toggleTool(tool.name, checked === true)
                            }
                          />
                          <span className="min-w-0">
                            <span className="flex items-center gap-1">
                              <Badge variant="secondary" className="font-mono text-[10px]">
                                {tool.name}
                              </Badge>
                            </span>
                            {tool.description && (
                              <span className="mt-0.5 block text-muted-foreground">
                                {tool.description}
                              </span>
                            )}
                          </span>
                        </label>
                      ))
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button onClick={handleSave} disabled={update.isPending}>
            {update.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
            {t('common.saveChanges')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
