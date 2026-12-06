'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { Download, Settings2, Share2 } from 'lucide-react'
import { toast } from 'sonner'
import { ChatPanel, type ChatPanelMessage } from '@/components/sources/ChatPanel'
import { ConversationSettingsDialog, type PendingConversationSettings } from '@/components/conversations/ConversationSettingsDialog'
import { ShareConversationDialog } from '@/components/conversations/ShareConversationDialog'
import { AttachmentPicker } from '@/components/conversations/AttachmentPicker'
import { useConversation } from '@/lib/hooks/use-conversation'
import {
  useConversations,
  useCreateConversation,
  useDeleteConversation,
  useUpdateConversation,
} from '@/lib/hooks/use-conversations'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useTranslation } from '@/lib/hooks/use-translation'
import { chatApi } from '@/lib/api/chat'
import { conversationsApi } from '@/lib/api/conversations'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type {
  Conversation,
  ConversationContextConfig,
  ConversationMode,
  NotebookResponse,
} from '@/lib/types/api'

export interface ConversationContextStats {
  sourcesInsights: number
  sourcesFull: number
  notesCount: number
  tokenCount?: number
  charCount?: number
}

interface ConversationWorkspaceProps {
  mode: ConversationMode
  notebookId?: string
  contextConfig?: ConversationContextConfig
  onContextStats?: (stats: ConversationContextStats) => void
  conversationId?: string | null
  onSelectConversation?: (id: string) => void
  onCreated?: (conversation: Conversation) => void
  title?: string
  readOnly?: boolean
  initialInput?: string
  pendingSettings?: PendingConversationSettings | null
  onPendingSettingsChange?: (settings: PendingConversationSettings | null) => void
}

function configCounts(config?: ConversationContextConfig) {
  const sourceModes = Object.values(config?.sources ?? {})
  const noteModes = Object.values(config?.notes ?? {})
  return {
    sourcesInsights: sourceModes.filter((value) => value === 'insights').length,
    sourcesFull: sourceModes.filter((value) => value === 'full content').length,
    notesCount: noteModes.filter((value) => value === 'full content').length,
  }
}

export function ConversationWorkspace({
  mode,
  notebookId,
  contextConfig,
  onContextStats,
  conversationId,
  onSelectConversation,
  onCreated,
  title,
  readOnly: readOnlyOverride = false,
  initialInput,
  pendingSettings: pendingSettingsOverride,
  onPendingSettingsChange,
}: ConversationWorkspaceProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const notebooksQuery = useNotebooks()
  const [selectedNotebookId, setSelectedNotebookId] = useState(notebookId ?? '')
  const [activeId, setActiveId] = useState<string | null>(conversationId ?? null)
  const [pendingModelOverride, setPendingModelOverride] = useState<string | null>(null)
  const [internalPendingSettings, setInternalPendingSettings] =
    useState<PendingConversationSettings | null>(null)
  const [draft, setDraft] = useState<{ version: number; text: string } | null>(
    null
  )
  const pendingSettings =
    pendingSettingsOverride !== undefined
      ? pendingSettingsOverride
      : internalPendingSettings
  const setPendingSettings = (settings: PendingConversationSettings | null) => {
    if (onPendingSettingsChange) onPendingSettingsChange(settings)
    else setInternalPendingSettings(settings)
  }
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [shareOpen, setShareOpen] = useState(false)
  const [editingMessage, setEditingMessage] = useState<ChatPanelMessage | null>(null)
  const [editDraft, setEditDraft] = useState('')
  const [contextStats, setContextStats] = useState<ConversationContextStats | undefined>()

  useEffect(() => {
    setSelectedNotebookId(notebookId ?? '')
  }, [notebookId])

  useEffect(() => {
    if (conversationId !== undefined) setActiveId(conversationId)
  }, [conversationId])

  const effectiveNotebookId = mode === 'rag' ? notebookId || selectedNotebookId : undefined
  const conversationParams = useMemo(
    () => ({
      mode,
      ...(effectiveNotebookId ? { notebook_id: effectiveNotebookId } : {}),
    }),
    [mode, effectiveNotebookId]
  )

  const conversationsQuery = useConversations(
    conversationParams,
    mode === 'model' || !!effectiveNotebookId
  )
  const createConversation = useCreateConversation()
  const updateConversation = useUpdateConversation(activeId ?? undefined)
  const deleteConversation = useDeleteConversation()
  const conversation = useConversation(activeId)

  useEffect(() => {
    if (activeId || conversationId !== undefined) return
    const first = conversationsQuery.data?.[0]
    if (first) setActiveId(first.id)
  }, [activeId, conversationId, conversationsQuery.data])

  useEffect(() => {
    if (mode === 'rag' && conversationId === undefined) setActiveId(null)
  }, [mode, effectiveNotebookId, conversationId])

  // Keep the RAG context token/char counts current without coupling the page
  // to the notebook chat hook.
  useEffect(() => {
    if (mode !== 'rag' || !effectiveNotebookId || !contextConfig) {
      setContextStats(undefined)
      return
    }
    let cancelled = false
    const load = async () => {
      try {
        const response = await chatApi.buildContext({
          notebook_id: effectiveNotebookId,
          context_config: contextConfig,
        })
        if (cancelled) return
        const stats = {
          ...configCounts(contextConfig),
          tokenCount: response.token_count,
          charCount: response.char_count,
        }
        setContextStats(stats)
        onContextStats?.(stats)
      } catch (error) {
        console.error('Failed to build RAG context stats:', error)
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [mode, effectiveNotebookId, contextConfig, onContextStats])

  const selectConversation = useCallback(
    (id: string) => {
      setActiveId(id)
      onSelectConversation?.(id)
    },
    [onSelectConversation]
  )

  const handleCreateSession = useCallback(
    async (sessionTitle: string) => {
      try {
        const created = await createConversation.mutateAsync({
          mode,
          ...(effectiveNotebookId ? { notebook_id: effectiveNotebookId } : {}),
          title: sessionTitle || t('chat.newConversation'),
          model_override: pendingModelOverride,
          ...(pendingSettings
            ? {
                system_prompt: pendingSettings.system_prompt,
                mcp_enabled: pendingSettings.mcp_enabled,
                mcp_tools: pendingSettings.mcp_tools,
              }
            : {}),
        })
        setPendingModelOverride(null)
        setPendingSettings(null)
        selectConversation(created.id)
        onCreated?.(created)
      } catch (error) {
        const err = error as {
          response?: { data?: { detail?: string } }
          message?: string
        }
        toast.error(
          getApiErrorMessage(
            err.response?.data?.detail || err.message,
            (key) => t(key),
            'apiErrors.failedToCreateSession'
          )
        )
      }
    },
    [
      createConversation,
      mode,
      effectiveNotebookId,
      pendingModelOverride,
      pendingSettings,
      selectConversation,
      onCreated,
      t,
    ]
  )

  const handleNewChatFromSelection = useCallback(
    async (text: string) => {
      const quoted = `> ${text.split('\n').join('\n> ')}\n\n`
      try {
        const created = await createConversation.mutateAsync({
          mode,
          ...(effectiveNotebookId ? { notebook_id: effectiveNotebookId } : {}),
          title: text.length > 40 ? `${text.slice(0, 40)}...` : text,
          model_override: pendingModelOverride,
          ...(pendingSettings
            ? {
                system_prompt: pendingSettings.system_prompt,
                mcp_enabled: pendingSettings.mcp_enabled,
                mcp_tools: pendingSettings.mcp_tools,
              }
            : {}),
        })
        setPendingModelOverride(null)
        setPendingSettings(null)
        setActiveId(created.id)
        onCreated?.(created)
        onSelectConversation?.(created.id)
        setDraft({ version: Date.now(), text: quoted })
      } catch (error) {
        const err = error as {
          response?: { data?: { detail?: string } }
          message?: string
        }
        toast.error(
          getApiErrorMessage(
            err.response?.data?.detail || err.message,
            (key) => t(key),
            'apiErrors.failedToCreateSession'
          )
        )
      }
    },
    [
      createConversation,
      mode,
      effectiveNotebookId,
      pendingModelOverride,
      pendingSettings,
      onCreated,
      onSelectConversation,
      t,
    ]
  )

  const handleSend = useCallback(
    async (content: string, modelOverride?: string): Promise<boolean> => {
      let targetId = activeId
      if (!targetId) {
        try {
          const created = await createConversation.mutateAsync({
            mode,
            ...(effectiveNotebookId ? { notebook_id: effectiveNotebookId } : {}),
            title: content.length > 30 ? `${content.slice(0, 30)}...` : content,
            model_override: modelOverride ?? pendingModelOverride,
            ...(pendingSettings
              ? {
                  system_prompt: pendingSettings.system_prompt,
                  mcp_enabled: pendingSettings.mcp_enabled,
                  mcp_tools: pendingSettings.mcp_tools,
                }
              : {}),
          })
          targetId = created.id
          setPendingModelOverride(null)
          setPendingSettings(null)
          setActiveId(created.id)
          onCreated?.(created)
          onSelectConversation?.(created.id)
        } catch (error) {
          const err = error as {
            response?: { data?: { detail?: string } }
            message?: string
          }
          toast.error(
            getApiErrorMessage(
              err.response?.data?.detail || err.message,
              (key) => t(key),
              'apiErrors.failedToCreateSession'
            )
          )
          return false
        }
      }

      return conversation.sendMessage(content, {
        sessionId: targetId,
        attachmentIds: conversation.attachments.map((attachment) => attachment.id),
        contextConfig,
      })
    },
    [
      activeId,
      createConversation,
      mode,
      effectiveNotebookId,
      pendingModelOverride,
      pendingSettings,
      onCreated,
      onSelectConversation,
      conversation,
      contextConfig,
      t,
    ]
  )

  const handleModelChange = useCallback(
    async (model?: string) => {
      if (!activeId) {
        setPendingModelOverride(model ?? null)
        return
      }
      try {
        await updateConversation.mutateAsync({ model_override: model ?? null })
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
    },
    [activeId, updateConversation, t]
  )

  const handleExport = useCallback(async () => {
    if (!activeId) return
    try {
      const markdown = await conversationsApi.exportMarkdown(activeId)
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      const safeTitle = (conversation.conversation?.title || 'conversation')
        .replace(/[^\w\- ]+/g, '')
        .trim()
        .replace(/\s+/g, '-')
      anchor.href = url
      anchor.download = `${safeTitle || 'conversation'}.md`
      document.body.appendChild(anchor)
      anchor.click()
      document.body.removeChild(anchor)
      URL.revokeObjectURL(url)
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
  }, [activeId, conversation.conversation?.title, t])

  const handleRegenerate = useCallback(
    (message: ChatPanelMessage) => {
      const index = conversation.messages.findIndex((item) => item.id === message.id)
      if (index < 0) return
      for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
        if (conversation.messages[cursor].type === 'human') {
          conversation.regenerate(conversation.messages[cursor].id)
          return
        }
      }
    },
    [conversation]
  )

  const openEdit = useCallback((message: ChatPanelMessage) => {
    setEditingMessage(message)
    setEditDraft(message.content)
  }, [])

  const handleEditSave = useCallback(async () => {
    if (!editingMessage) return
    const draft = editDraft.trim()
    if (!draft) return
    const sent = await conversation.regenerate(editingMessage.id, draft)
    if (sent) setEditingMessage(null)
  }, [editingMessage, editDraft, conversation])

  const isReadOnly = readOnlyOverride || conversation.readOnly
  const currentConversation = conversation.conversation ?? null
  const workspaceTitle =
    title ??
    (mode === 'model' ? t('navigation.chat') : t('navigation.ragAndSearch'))

  if (mode === 'rag' && !effectiveNotebookId) {
    return (
      <Card className="h-full flex flex-col">
        <CardContent className="flex-1 flex flex-col items-center justify-center gap-3 p-6 text-center">
          <p className="text-sm font-medium">{t('chat.notebookRequired')}</p>
          <p className="text-xs text-muted-foreground">
            {t('chat.notebookRequiredDesc')}
          </p>
          <Select
            value={selectedNotebookId}
            onValueChange={(value) => {
              setSelectedNotebookId(value)
              setActiveId(null)
            }}
          >
            <SelectTrigger className="w-full max-w-sm" aria-label={t('common.notebook')}>
              <SelectValue placeholder={t('common.notebook')} />
            </SelectTrigger>
            <SelectContent>
              {(notebooksQuery.data ?? []).map((notebook: NotebookResponse) => (
                <SelectItem key={notebook.id} value={notebook.id}>
                  {notebook.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardContent>
      </Card>
    )
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <h2 className="truncate font-display text-sm font-semibold">
            {currentConversation?.title || workspaceTitle}
          </h2>
          <Badge variant="outline" className="text-[10px]">
            {mode === 'rag' ? t('chat.modeRag') : t('chat.modeModel')}
          </Badge>
          {isReadOnly && (
            <Badge variant="secondary" className="text-[10px]">
              {t('chat.sharedReadOnly')}
            </Badge>
          )}
        </div>

        {(mode === 'model' || activeId) && (
          <div className="flex items-center gap-1">
            {!isReadOnly && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 px-2"
                onClick={() => setSettingsOpen(true)}
                aria-label={t('navigation.settings')}
              >
                <Settings2 className="h-3.5 w-3.5" />
              </Button>
            )}
            {activeId && (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2"
                  onClick={handleExport}
                  aria-label={t('chat.exportMarkdown')}
                >
                  <Download className="h-3.5 w-3.5" />
                </Button>
                {!isReadOnly && !currentConversation?.shared && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 px-2"
                    onClick={() => setShareOpen(true)}
                    aria-label={t('chat.share')}
                  >
                    <Share2 className="h-3.5 w-3.5" />
                  </Button>
                )}
              </>
            )}
          </div>
        )}

        {mode === 'rag' && !notebookId && (
          <Select
            value={selectedNotebookId}
            onValueChange={(value) => {
              setSelectedNotebookId(value)
              setActiveId(null)
            }}
          >
            <SelectTrigger className="h-8 w-[200px]" aria-label={t('common.notebook')}>
              <SelectValue placeholder={t('common.notebook')} />
            </SelectTrigger>
            <SelectContent>
              {(notebooksQuery.data ?? []).map((notebook: NotebookResponse) => (
                <SelectItem key={notebook.id} value={notebook.id}>
                  {notebook.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>

      <div className="flex-1 min-h-0">
        <ChatPanel
          title={workspaceTitle}
          contextType={mode === 'rag' ? 'notebook' : 'model'}
          messages={conversation.messages}
          isStreaming={conversation.isStreaming || conversation.isDeciding}
          contextIndicators={null}
          onSendMessage={handleSend}
          modelOverride={
            currentConversation?.model_override ?? pendingModelOverride ?? undefined
          }
          onModelChange={isReadOnly ? undefined : handleModelChange}
          sessions={conversationsQuery.data ?? []}
          currentSessionId={activeId}
          onCreateSession={(sessionTitle) => handleCreateSession(sessionTitle)}
          onSelectSession={selectConversation}
          onDeleteSession={(id) => {
            deleteConversation.mutate(id)
            if (id === activeId) setActiveId(null)
          }}
          onUpdateSession={(id, sessionTitle) => {
            if (id === activeId) {
              updateConversation.mutate({ title: sessionTitle })
            } else {
              conversationsApi
                .update(id, { title: sessionTitle })
                .then(() =>
                  queryClient.invalidateQueries({ queryKey: ['conversations'] })
                )
                .catch((error) => {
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
                })
            }
          }}
          loadingSessions={conversationsQuery.isLoading}
          notebookContextStats={contextStats}
          notebookId={effectiveNotebookId}
          suggestions={conversation.suggestions}
          readOnly={isReadOnly}
          initialInput={draft ? draft.text : initialInput}
          draftVersion={draft?.version ?? 0}
          onNewChatFromSelection={handleNewChatFromSelection}
          attachmentControls={
            activeId && !isReadOnly ? (
              <AttachmentPicker
                sessionId={activeId}
                notebookId={effectiveNotebookId}
                attachments={conversation.attachments}
                onAttached={conversation.addAttachment}
                onDetached={(attachmentId) => {
                  conversationsApi
                    .detach(activeId, attachmentId)
                    .then(() => conversation.removeAttachment(attachmentId))
                    .catch((error) => {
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
                    })
                }}
                disabled={conversation.isStreaming}
              />
            ) : null
          }
          toolCall={conversation.pendingToolCall}
          onToolDecision={(_callId, approved) => {
            if (approved) conversation.approveToolCall()
            else conversation.rejectToolCall()
          }}
          isToolDecisionPending={conversation.isDeciding}
          onEditMessage={openEdit}
          onRegenerateMessage={handleRegenerate}
        />
      </div>

      {settingsOpen && (
        <ConversationSettingsDialog
          conversation={currentConversation}
          mode={mode}
          pendingSettings={pendingSettings}
          onSavePendingSettings={setPendingSettings}
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
        />
      )}

      {activeId && (
        <ShareConversationDialog
          conversationId={activeId}
          open={shareOpen}
          onOpenChange={setShareOpen}
        />
      )}

      <Dialog
        open={!!editingMessage}
        onOpenChange={(open) => {
          if (!open) setEditingMessage(null)
        }}
      >
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader>
            <DialogTitle>{t('chat.editMessage')}</DialogTitle>
          </DialogHeader>
          <Textarea
            value={editDraft}
            onChange={(event) => setEditDraft(event.target.value)}
            rows={5}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditingMessage(null)}>
              {t('common.cancel')}
            </Button>
            <Button onClick={handleEditSave} disabled={!editDraft.trim()}>
              {t('chat.regenerate')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default ConversationWorkspace
