'use client'

import { memo, useCallback, useState, useRef, useEffect, useId, ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Bot, User, Send, Loader2, FileText, Lightbulb, StickyNote, Clock } from 'lucide-react'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import {
  SourceChatMessage,
  SourceChatContextIndicator,
  BaseChatSession
} from '@/lib/types/api'
import { ModelSelector } from './ModelSelector'
import { SessionManager } from '@/components/sources/SessionManager'
import { MessageActions } from '@/components/sources/MessageActions'
import { convertReferencesToCompactMarkdown, createCompactReferenceLinkComponent } from '@/lib/utils/source-references'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { toast } from 'sonner'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useModelDefaults } from '@/lib/hooks/use-models'
import { cn } from '@/lib/utils'

interface NotebookContextStats {
  sourcesInsights: number
  sourcesFull: number
  notesCount: number
  tokenCount?: number
  charCount?: number
}

interface ChatPanelProps {
  messages: SourceChatMessage[]
  isStreaming: boolean
  contextIndicators: SourceChatContextIndicator | null
  // Resolves to false when the send failed
  onSendMessage: (message: string, modelOverride?: string) => Promise<boolean>
  modelOverride?: string
  onModelChange?: (model?: string) => void
  // Session management props
  sessions?: BaseChatSession[]
  currentSessionId?: string | null
  onCreateSession?: (title: string) => void
  onSelectSession?: (sessionId: string) => void
  onDeleteSession?: (sessionId: string) => void
  onUpdateSession?: (sessionId: string, title: string) => void
  loadingSessions?: boolean
  // Generic props for reusability
  title?: string
  contextType?: 'source' | 'notebook'
  // Notebook context stats (for notebook chat)
  notebookContextStats?: NotebookContextStats
  // Notebook ID for saving notes
  notebookId?: string
  // Workspace controls (panel toggles) rendered in the chat header
  headerActions?: ReactNode
  // Notebook chat: model/context live in the header instead of the composer
  headerControls?: boolean
}

export function ChatPanel({
  messages,
  isStreaming,
  contextIndicators,
  onSendMessage,
  modelOverride,
  onModelChange,
  sessions = [],
  currentSessionId,
  onCreateSession,
  onSelectSession,
  onDeleteSession,
  onUpdateSession,
  loadingSessions = false,
  title,
  contextType = 'source',
  notebookContextStats,
  notebookId,
  headerActions,
  headerControls = false
}: ChatPanelProps) {
  const { t } = useTranslation()
  const [sessionManagerOpen, setSessionManagerOpen] = useState(false)
  const scrollAreaRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const { openModal } = useModalManager()

  // Stable reference-click handler so memoized messages don't re-render on
  // composer keystrokes (which no longer re-render this component at all, since
  // the input state lives in the ChatComposer child).
  const handleReferenceClick = useCallback((type: string, id: string) => {
    const modalType = type === 'source_insight' ? 'insight' : type as 'source' | 'note' | 'insight'

    try {
      openModal(modalType, id)
      // Note: The modal system uses URL parameters and doesn't throw errors for missing items.
      // The modal component itself will handle displaying "not found" states.
      // This try-catch is here for future enhancements or unexpected errors.
    } catch {
      toast.error(t('common.noResults'))
    }
  }, [openModal, t])

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  return (
    <>
    <Card className="flex flex-col h-full flex-1 gap-0 overflow-hidden py-0">
      <CardHeader className="px-4 py-2 flex-shrink-0">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <CardTitle className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <span aria-hidden className="h-3.5 w-[3px] rounded-full bg-teal" />
              {title || (contextType === 'source' ? t('chat.chatWith', { name: t('navigation.sources') }) : t('chat.chatWith', { name: t('common.notebook') }))}
            </CardTitle>
            {headerActions}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {headerControls && onModelChange && (
              <div role="group" aria-label={t('chat.model')} className="min-w-0">
                <ModelSelector
                  currentModel={modelOverride}
                  onModelChange={onModelChange}
                  disabled={isStreaming}
                />
              </div>
            )}
            {headerControls && notebookContextStats && (
              <ContextChip stats={notebookContextStats} />
            )}
            {onSelectSession && onCreateSession && onDeleteSession && (
            <Dialog open={sessionManagerOpen} onOpenChange={setSessionManagerOpen}>
              <Button
                variant="ghost"
                size="sm"
                className="gap-2 text-muted-foreground"
                onClick={() => setSessionManagerOpen(true)}
                // Switching mid-reply would show the old session's messages (#1391)
                disabled={loadingSessions || isStreaming}
              >
                <Clock className="h-4 w-4" />
                <span className="text-xs">{t('chat.sessions')}</span>
              </Button>
              <DialogContent className="sm:max-w-[420px] p-0 overflow-hidden">
                <DialogTitle className="sr-only">{t('chat.sessionsTitle')}</DialogTitle>
                <SessionManager
                  sessions={sessions}
                  currentSessionId={currentSessionId ?? null}
                  onCreateSession={(title) => onCreateSession?.(title)}
                  onSelectSession={(sessionId) => {
                    onSelectSession(sessionId)
                    setSessionManagerOpen(false)
                  }}
                  onUpdateSession={(sessionId, title) => onUpdateSession?.(sessionId, title)}
                  onDeleteSession={(sessionId) => onDeleteSession?.(sessionId)}
                  loadingSessions={loadingSessions}
                />
              </DialogContent>
            </Dialog>
          )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="flex-1 flex flex-col min-h-0 p-0">
        <ScrollArea type="always" className="flex-1 min-h-0 px-4" ref={scrollAreaRef}>
          <div
            data-testid="chat-message-column"
            className="mx-auto w-full max-w-[72ch] space-y-4 py-4"
          >
            {messages.length === 0 ? (
              <div className="text-center text-muted-foreground py-8">
                <Bot className="h-12 w-12 mx-auto mb-4 opacity-50" />
                <p className="text-sm">
                  {contextType === 'source' ? t('chat.startConversationSource') : t('chat.startConversationNotebook')}
                </p>
                <p className="text-xs mt-2">{t('chat.askQuestions')}</p>
              </div>
            ) : (
              messages.map((message) => (
                <ChatMessage
                  key={message.id}
                  message={message}
                  notebookId={notebookId}
                  onReferenceClick={handleReferenceClick}
                />
              ))
            )}
            {isStreaming && (
              <div className="flex gap-3 justify-start">
                <div className="flex-shrink-0">
                  <div className="h-8 w-8 rounded-full bg-teal-tint flex items-center justify-center">
                    <Bot className="h-4 w-4 text-teal" />
                  </div>
                </div>
                <div className="rounded-lg px-4 py-2 bg-card border">
                  <Loader2 className="h-4 w-4 animate-spin" />
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
        </ScrollArea>

        {/* Context Indicators */}
        {contextIndicators && (
          <div className="border-t px-4 py-2">
            <div className="flex flex-wrap gap-2 text-xs">
              {contextIndicators.sources?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <FileText className="h-3 w-3" />
                  {t('chat.sourcesCount', { count: contextIndicators.sources.length })}
                </Badge>
              )}
              {contextIndicators.insights?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <Lightbulb className="h-3 w-3" />
                  {contextIndicators.insights.length} {contextIndicators.insights.length === 1 ? t('common.insight') : t('common.insights')}
                </Badge>
              )}
              {contextIndicators.notes?.length > 0 && (
                <Badge variant="outline" className="gap-1">
                  <StickyNote className="h-3 w-3" />
                  {contextIndicators.notes.length} {contextIndicators.notes.length === 1 ? t('common.note') : t('common.notes')}
                </Badge>
              )}
            </div>
          </div>
        )}

        {/* Input Area */}
        <ChatComposer
          onSendMessage={onSendMessage}
          isStreaming={isStreaming}
          modelOverride={modelOverride}
          onModelChange={onModelChange}
          contextStats={notebookContextStats}
          showModelControls={!headerControls}
        />
      </CardContent>
    </Card>

    </>
  )
}

// Composer owns the input state so keystrokes (including IME composition) only
// re-render this small component instead of the whole message history.
interface ChatComposerProps {
  onSendMessage: (message: string, modelOverride?: string) => Promise<boolean>
  isStreaming: boolean
  modelOverride?: string
  onModelChange?: (model?: string) => void
  contextStats?: NotebookContextStats
  showModelControls?: boolean
}

function formatCount(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`
  return String(value)
}

function ContextChip({ stats }: { stats: NotebookContextStats }) {
  const { t } = useTranslation()
  const sources = stats.sourcesFull + stats.sourcesInsights
  if (sources === 0 && stats.notesCount === 0) return null

  const label = [
    sources > 0 ? t('chat.sourcesCount', { count: sources }) : null,
    stats.notesCount > 0
      ? `${stats.notesCount} ${t('common.notes')}`
      : null,
    stats.tokenCount
      ? t('chat.tokens', { value: formatCount(stats.tokenCount) })
      : null,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <div
      data-testid="chat-context-chip"
      role="group"
      className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground"
      aria-label={label}
      title={stats.charCount ? `${stats.charCount} chars` : undefined}
    >
      {sources > 0 && (
        <span className="flex items-center gap-1">
          <FileText className="h-3 w-3" />
          {sources}
        </span>
      )}
      {stats.notesCount > 0 && (
        <span className="flex items-center gap-1">
          <StickyNote className="h-3 w-3" />
          {stats.notesCount}
        </span>
      )}
      {stats.tokenCount ? (
        <span className="truncate">
          {t('chat.tokens', { value: formatCount(stats.tokenCount) })}
        </span>
      ) : null}
    </div>
  )
}

function ChatComposer({
  onSendMessage,
  isStreaming,
  modelOverride,
  onModelChange,
  contextStats,
  showModelControls = true
}: ChatComposerProps) {
  const { t } = useTranslation()
  const chatInputId = useId()
  const [input, setInput] = useState('')

  // Without a default chat model or a per-session override the request can
  // only fail, so don't offer it (Ask does the same). Unknown while loading.
  const { data: modelDefaults } = useModelDefaults()
  const noChatModel = !modelOverride && !!modelDefaults && !modelDefaults.default_chat_model

  const handleSend = async () => {
    const message = input.trim()
    if (message && !isStreaming && !noChatModel) {
      setInput('')
      // Give the text back if the send failed, so it isn't lost (#1391),
      // unless something new was typed while it was pending
      const sent = await onSendMessage(message, modelOverride)
      if (!sent) {
        setInput(currentInput => currentInput || message)
      }
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Detect platform for correct modifier key
    const isMac = typeof navigator !== 'undefined' && navigator.userAgent.toUpperCase().indexOf('MAC') >= 0
    const isModifierPressed = isMac ? e.metaKey : e.ctrlKey

    if (e.key === 'Enter' && isModifierPressed) {
      e.preventDefault()
      handleSend()
    }
  }

  // Detect platform for placeholder text
  const isMac = typeof navigator !== 'undefined' && navigator.userAgent.toUpperCase().indexOf('MAC') >= 0
  const keyHint = isMac ? '⌘+Enter' : 'Ctrl+Enter'

  return (
    <div className="shrink-0 border-t px-4 py-1.5">
      <div className="mx-auto w-full max-w-[72ch] space-y-1">
        {noChatModel && (
          <p className="text-xs text-muted-foreground" role="status">{t('chat.noChatModel')}</p>
        )}

        <div className="rounded-lg border bg-card p-1 focus-within:ring-2 focus-within:ring-ring">
          <div className="flex items-end gap-2">
            <Textarea
              id={chatInputId}
              name="chat-message"
              autoComplete="off"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={`${t('chat.sendPlaceholder')} (${t('chat.pressToSend', { key: keyHint })})`}
              disabled={isStreaming}
              className="min-h-[36px] max-h-[120px] min-w-0 flex-1 resize-none border-0 bg-transparent px-2 py-1.5 shadow-none focus-visible:ring-0"
              rows={1}
            />
            <Button
              onClick={handleSend}
              disabled={!input.trim() || isStreaming || noChatModel}
              size="icon"
              className="h-9 w-9 shrink-0"
              aria-label={t('chat.send')}
            >
              {isStreaming ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
            </Button>
          </div>
          {showModelControls && (
            <div className="mt-1.5 flex min-w-0 flex-wrap items-center gap-2 sm:flex-nowrap">
              {onModelChange && (
                <div role="group" aria-label={t('chat.model')} className="min-w-0">
                  <ModelSelector
                    currentModel={modelOverride}
                    onModelChange={onModelChange}
                    disabled={isStreaming}
                  />
                </div>
              )}
              {contextStats && <ContextChip stats={contextStats} />}
              <span className="ml-auto hidden shrink-0 text-[11px] text-muted-foreground sm:inline">
                {keyHint}
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// Single chat message row. Memoized so historical messages don't re-render when
// unrelated state (e.g. the composer input) changes.
interface ChatMessageProps {
  message: SourceChatMessage
  notebookId?: string
  onReferenceClick: (type: string, id: string) => void
}

const ChatMessage = memo(function ChatMessage({
  message,
  notebookId,
  onReferenceClick
}: ChatMessageProps) {
  return (
    <div
      className={cn(
        'flex w-full min-w-0 gap-3',
        message.type === 'human' ? 'justify-end' : 'justify-start'
      )}
    >
      {message.type === 'ai' && (
        <div className="flex-shrink-0">
          <div className="h-8 w-8 rounded-full bg-teal-tint flex items-center justify-center">
            <Bot className="h-4 w-4 text-teal" />
          </div>
        </div>
      )}
      <div
        className={cn(
          'flex min-w-0 flex-col gap-2',
          message.type === 'human' ? 'max-w-[80%]' : 'min-w-0 flex-1'
        )}
      >
        {message.type === 'ai' ? (
          <div className="min-w-0 max-w-full">
            <AIMessageContent
              content={message.content}
              onReferenceClick={onReferenceClick}
            />
          </div>
        ) : (
          <div className="max-w-full rounded-lg border bg-muted px-4 py-2">
            <p className="text-sm break-words [overflow-wrap:anywhere]">
              {message.content}
            </p>
          </div>
        )}
        {message.type === 'ai' && (
          <MessageActions
            content={message.content}
            notebookId={notebookId}
          />
        )}
      </div>
      {message.type === 'human' && (
        <div className="flex-shrink-0">
          <div className="h-8 w-8 rounded-full bg-muted border flex items-center justify-center">
            <User className="h-4 w-4 text-muted-foreground" />
          </div>
        </div>
      )}
    </div>
  )
})

// Helper component to render AI messages with clickable references
function AIMessageContent({
  content,
  onReferenceClick
}: {
  content: string
  onReferenceClick: (type: string, id: string) => void
}) {
  const { t } = useTranslation()
  // Convert references to compact markdown with numbered citations
  const markdownWithCompactRefs = convertReferencesToCompactMarkdown(content, t('common.references'))

  // Create custom link component for compact references
  const LinkComponent = createCompactReferenceLinkComponent(onReferenceClick)

  return (
    <MarkdownRenderer components={{
      a: LinkComponent
    }}>
      {markdownWithCompactRefs}
    </MarkdownRenderer>
  )
}
