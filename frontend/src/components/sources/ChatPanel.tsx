'use client'

import { memo, useCallback, useEffect, useState, useRef, useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import {
  Bot,
  User,
  Send,
  Loader2,
  FileText,
  Lightbulb,
  StickyNote,
  Clock,
  Paperclip,
  ImagePlus,
  X,
  AlertCircle,
} from 'lucide-react'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import {
  BaseChatSession,
  ConversationAttachment,
  ConversationCitation,
  ConversationToolCall,
} from '@/lib/types/api'
import { ModelSelector } from './ModelSelector'
import { ContextIndicator } from '@/components/common/ContextIndicator'
import { SessionManager } from '@/components/sources/SessionManager'
import { MessageActions } from '@/components/sources/MessageActions'
import { ToolCallApproval } from '@/components/conversations/ToolCallApproval'
import { SelectionToolbar } from '@/components/conversations/SelectionToolbar'
import { SelectionExplanationDialog } from '@/components/conversations/SelectionExplanationDialog'
import { convertReferencesToCompactMarkdown, createCompactReferenceLinkComponent } from '@/lib/utils/source-references'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { toast } from 'sonner'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useModelDefaults } from '@/lib/hooks/use-models'

interface NotebookContextStats {
  sourcesInsights: number
  sourcesFull: number
  notesCount: number
  tokenCount?: number
  charCount?: number
}

export interface ChatPanelMessage {
  id: string
  type: 'human' | 'ai' | 'tool'
  content: string
  status?: 'complete' | 'error'
  model?: string | null
  citations?: ConversationCitation[]
  attachments?: ConversationAttachment[]
  timestamp?: string
}

export interface ChatPanelAttachment extends ConversationAttachment {
  title?: string | null
}

interface ChatPanelProps {
  messages: ChatPanelMessage[]
  isStreaming: boolean
  contextIndicators: {
    sources?: string[]
    insights?: string[]
    notes?: string[]
  } | null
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
  contextType?: 'source' | 'notebook' | 'model'
  // Notebook context stats (for notebook chat)
  notebookContextStats?: NotebookContextStats
  // Notebook ID for saving notes
  notebookId?: string
  // Shared conversation workspace props
  attachments?: ChatPanelAttachment[]
  attachmentControls?: ReactNode
  onAttachFiles?: (files: File[]) => void
  onRemoveAttachment?: (attachmentId: string) => void
  toolCall?: ConversationToolCall | null
  onToolDecision?: (callId: string, approved: boolean) => void
  isToolDecisionPending?: boolean
  messageExtras?: (message: ChatPanelMessage) => ReactNode
  onEditMessage?: (message: ChatPanelMessage) => void
  onRegenerateMessage?: (message: ChatPanelMessage) => void
  readOnly?: boolean
  initialInput?: string
  draftVersion?: number
  suggestions?: string[]
  onNewChatFromSelection?: (text: string) => void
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
  attachments = [],
  attachmentControls,
  onAttachFiles,
  onRemoveAttachment,
  toolCall,
  onToolDecision,
  isToolDecisionPending = false,
  messageExtras,
  onEditMessage,
  onRegenerateMessage,
  readOnly = false,
  initialInput,
  draftVersion = 0,
  suggestions = [],
  onNewChatFromSelection,
}: ChatPanelProps) {
  const { t } = useTranslation()
  const [sessionManagerOpen, setSessionManagerOpen] = useState(false)
  const [explanation, setExplanation] = useState<{
    selection: string
    message: string
  } | null>(null)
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

  const latestAiId = [...messages].reverse().find((message) => message.type === 'ai')?.id
  const latestHumanId = [...messages].reverse().find((message) => message.type === 'human')?.id
  const handleExplainSelection = useCallback(
    (selection: string, message: string) =>
      setExplanation({ selection, message }),
    []
  )
  const emptyStateMessage =
    contextType === 'source'
      ? t('chat.startConversationSource')
      : contextType === 'notebook'
        ? t('chat.startConversationNotebook')
        : t('chat.startConversationModel')
  const sendPlaceholder =
    contextType === 'model' ? t('chat.sendPlaceholderModel') : t('chat.sendPlaceholder')

  return (
    <>
    <Card className="flex flex-col h-full flex-1 overflow-hidden">
      <CardHeader className="pb-3 flex-shrink-0">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.13em] text-muted-foreground">
            <span aria-hidden className="h-3.5 w-[3px] rounded-full bg-teal" />
            {title || (contextType === 'source' ? t('chat.chatWith', { name: t('navigation.sources') }) : contextType === 'notebook' ? t('chat.chatWith', { name: t('common.notebook') }) : t('navigation.chat'))}
          </CardTitle>
          <div className="flex items-center gap-1">
            {!readOnly && onSelectSession && onCreateSession && onDeleteSession && (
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
        <ScrollArea className="flex-1 min-h-0 px-4" ref={scrollAreaRef}>
          <div className="space-y-4 py-4">
            {messages.length === 0 ? (
              <div className="text-center text-muted-foreground py-8">
                <Bot className="h-12 w-12 mx-auto mb-4 opacity-50" />
                <p className="text-sm">
                  {emptyStateMessage}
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
                  readOnly={readOnly}
                  messageExtras={messageExtras}
                  onEditMessage={message.id === latestHumanId ? onEditMessage : undefined}
                  onRegenerateMessage={message.id === latestAiId ? onRegenerateMessage : undefined}
                  onExplainSelection={
                    !readOnly && !isStreaming && onNewChatFromSelection
                      ? handleExplainSelection
                      : undefined
                  }
                  onNewChatFromSelection={
                    !readOnly && !isStreaming
                      ? onNewChatFromSelection
                      : undefined
                  }
                />
              ))
            )}
            {!isStreaming && !readOnly && suggestions.length > 0 && (
              <div className="pt-1">
                <p className="text-xs font-medium text-muted-foreground">
                  {t('chat.suggestedQuestions')}
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {suggestions.map((question) => (
                    <button
                      key={question}
                      type="button"
                      onClick={() => {
                        void onSendMessage(question)
                      }}
                      className="rounded-full border bg-card px-3 py-1.5 text-left text-xs transition-colors hover:border-teal hover:bg-teal-tint"
                    >
                      {question}
                    </button>
                  ))}
                </div>
              </div>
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
              {(contextIndicators.sources?.length ?? 0) > 0 && (
                <Badge variant="outline" className="gap-1">
                  <FileText className="h-3 w-3" />
                  {t('chat.sourcesCount', { count: contextIndicators.sources?.length ?? 0 })}
                </Badge>
              )}
              {(contextIndicators.insights?.length ?? 0) > 0 && (
                <Badge variant="outline" className="gap-1">
                  <Lightbulb className="h-3 w-3" />
                  {contextIndicators.insights?.length} {contextIndicators.insights?.length === 1 ? t('common.insight') : t('common.insights')}
                </Badge>
              )}
              {(contextIndicators.notes?.length ?? 0) > 0 && (
                <Badge variant="outline" className="gap-1">
                  <StickyNote className="h-3 w-3" />
                  {contextIndicators.notes?.length} {contextIndicators.notes?.length === 1 ? t('common.note') : t('common.notes')}
                </Badge>
              )}
            </div>
          </div>
        )}

        {/* Notebook Context Indicator */}
        {notebookContextStats && (
          <ContextIndicator
            sourcesInsights={notebookContextStats.sourcesInsights}
            sourcesFull={notebookContextStats.sourcesFull}
            notesCount={notebookContextStats.notesCount}
            tokenCount={notebookContextStats.tokenCount}
            charCount={notebookContextStats.charCount}
          />
        )}

        {/* Attachments */}
        {attachmentControls}
        {attachments.length > 0 && (
          <div className="border-t px-4 py-2 space-y-1.5">
            {attachments.map((attachment) => {
              const processing = ['new', 'queued', 'running', 'processing', 'unknown'].includes(
                attachment.status ?? ''
              )
              return (
                <div key={attachment.id} className="flex items-center gap-2 text-xs">
                  <Paperclip className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="truncate flex-1">
                    {attachment.title || attachment.source_id}
                  </span>
                  {processing ? (
                    <span className="flex items-center gap-1 text-muted-foreground">
                      <Loader2 className="h-3 w-3 animate-spin" />
                      {t('common.processing')}
                    </span>
                  ) : (
                    <Badge variant="outline" className="text-[10px]">
                      {attachment.mode === 'vision' ? t('chat.attachImages') : t('chat.attachFiles')}
                    </Badge>
                  )}
                  {!readOnly && onRemoveAttachment && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 w-6 p-0"
                      onClick={() => onRemoveAttachment(attachment.id)}
                      aria-label={`${t('common.remove')}: ${attachment.title || attachment.source_id}`}
                    >
                      <X className="h-3 w-3" />
                    </Button>
                  )}
                </div>
              )
            })}
          </div>
        )}

        {/* Pending MCP tool approval */}
        {toolCall && onToolDecision && (
          <ToolCallApproval
            toolCall={toolCall}
            onDecision={onToolDecision}
            isPending={isToolDecisionPending}
          />
        )}

        {readOnly && (
          <div className="border-t px-4 py-2 text-xs text-muted-foreground" role="status">
            {t('chat.sharedReadOnly')}
          </div>
        )}

        {/* Input Area */}
        {!readOnly && (
          <ChatComposer
            onSendMessage={onSendMessage}
            isStreaming={isStreaming}
            modelOverride={modelOverride}
            onModelChange={onModelChange}
            onAttachFiles={onAttachFiles}
            initialInput={initialInput}
            draftVersion={draftVersion}
            sendPlaceholder={sendPlaceholder}
          />
        )}
      </CardContent>
    </Card>

    {explanation && currentSessionId && (
      <SelectionExplanationDialog
        open
        onOpenChange={(open) => {
          if (!open) setExplanation(null)
        }}
        sessionId={currentSessionId}
        selection={explanation.selection}
        message={explanation.message}
      />
    )}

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
  onAttachFiles?: (files: File[]) => void
  initialInput?: string
  draftVersion?: number
  sendPlaceholder: string
}

function ChatComposer({
  onSendMessage,
  isStreaming,
  modelOverride,
  onModelChange,
  onAttachFiles,
  initialInput,
  draftVersion = 0,
  sendPlaceholder,
}: ChatComposerProps) {
  const { t } = useTranslation()
  const chatInputId = useId()
  const fileInputId = useId()
  const imageInputId = useId()
  const [input, setInput] = useState(initialInput ?? '')
  const fileInputRef = useRef<HTMLInputElement>(null)
  const imageInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (initialInput) setInput(initialInput)
  }, [initialInput, draftVersion])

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

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0 || !onAttachFiles) return
    onAttachFiles(Array.from(files))
  }

  // Detect platform for placeholder text
  const isMac = typeof navigator !== 'undefined' && navigator.userAgent.toUpperCase().indexOf('MAC') >= 0
  const keyHint = isMac ? '⌘+Enter' : 'Ctrl+Enter'

  return (
    <div className="flex-shrink-0 p-4 space-y-3 border-t">
      {/* Model selector */}
      {onModelChange && (
        <div className="flex items-center justify-between">
          <span className="text-xs text-muted-foreground">{t('chat.model')}</span>
          <ModelSelector
            currentModel={modelOverride}
            onModelChange={onModelChange}
            disabled={isStreaming}
          />
        </div>
      )}

      {noChatModel && (
        <p className="text-xs text-muted-foreground" role="status">{t('chat.noChatModel')}</p>
      )}

      <div className="flex gap-2 items-end min-w-0">
        {onAttachFiles && (
          <>
            <input
              id={fileInputId}
              ref={fileInputRef}
              type="file"
              multiple
              className="sr-only"
              onChange={(event) => {
                handleFiles(event.target.files)
                event.target.value = ''
              }}
            />
            <input
              id={imageInputId}
              ref={imageInputRef}
              type="file"
              accept="image/*"
              multiple
              className="sr-only"
              onChange={(event) => {
                handleFiles(event.target.files)
                event.target.value = ''
              }}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-[40px] w-[40px] flex-shrink-0"
              onClick={() => fileInputRef.current?.click()}
              disabled={isStreaming}
              aria-label={t('chat.attachFiles')}
              title={t('chat.attachFiles')}
            >
              <Paperclip className="h-4 w-4" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-[40px] w-[40px] flex-shrink-0"
              onClick={() => imageInputRef.current?.click()}
              disabled={isStreaming}
              aria-label={t('chat.attachImages')}
              title={t('chat.attachImages')}
            >
              <ImagePlus className="h-4 w-4" />
            </Button>
          </>
        )}
        <Textarea
          id={chatInputId}
          name="chat-message"
          autoComplete="off"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={`${sendPlaceholder} (${t('chat.pressToSend', { key: keyHint })})`}
          disabled={isStreaming}
          className="flex-1 min-h-[40px] max-h-[100px] resize-none py-2 px-3 min-w-0"
          rows={1}
        />
        <Button
          onClick={handleSend}
          disabled={!input.trim() || isStreaming || noChatModel}
          size="icon"
          className="h-[40px] w-[40px] flex-shrink-0"
          aria-label={t('chat.send')}
        >
          {isStreaming ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
        </Button>
      </div>
    </div>
  )
}

// Single chat message row. Memoized so historical messages don't re-render when
// unrelated state (e.g. the composer input) changes.
interface ChatMessageProps {
  message: ChatPanelMessage
  notebookId?: string
  onReferenceClick: (type: string, id: string) => void
  readOnly?: boolean
  onEditMessage?: (message: ChatPanelMessage) => void
  onRegenerateMessage?: (message: ChatPanelMessage) => void
  messageExtras?: (message: ChatPanelMessage) => ReactNode
  onExplainSelection?: (selection: string, message: string) => void
  onNewChatFromSelection?: (text: string) => void
}

const ChatMessage = memo(function ChatMessage({
  message,
  notebookId,
  onReferenceClick,
  readOnly = false,
  onEditMessage,
  onRegenerateMessage,
  messageExtras,
  onExplainSelection,
  onNewChatFromSelection,
}: ChatMessageProps) {
  const { t } = useTranslation()
  const selectionRef = useRef<HTMLDivElement>(null)

  if (message.type === 'tool') {
    return (
      <div className="flex justify-center">
        <Badge variant="secondary" className="text-xs gap-1">
          <Bot className="h-3 w-3" />
          {message.content}
        </Badge>
      </div>
    )
  }

  return (
    <div
      className={`flex gap-3 ${
        message.type === 'human' ? 'justify-end' : 'justify-start'
      }`}
    >
      {message.type === 'ai' && (
        <div className="flex-shrink-0">
          <div className="h-8 w-8 rounded-full bg-teal-tint flex items-center justify-center">
            <Bot className="h-4 w-4 text-teal" />
          </div>
        </div>
      )}
      <div className="flex flex-col gap-2 max-w-[80%] min-w-0">
        <div
          ref={message.type === 'ai' ? selectionRef : undefined}
          className={`rounded-lg px-4 py-2 border ${
            message.type === 'human'
              ? 'bg-muted'
              : message.status === 'error'
                ? 'bg-destructive/5 border-destructive/40'
                : 'bg-card'
          }`}
        >
          {message.type === 'ai' ? (
            <>
              <AIMessageContent
                content={message.content}
                onReferenceClick={onReferenceClick}
              />
              {message.status === 'error' && (
                <p className="mt-2 flex items-center gap-1 text-xs text-destructive">
                  <AlertCircle className="h-3 w-3" />
                  {t('common.error')}
                </p>
              )}
              {(message.citations?.length ?? 0) > 0 && (
                <div className="mt-2 flex flex-wrap items-center gap-1">
                  <span className="text-[10px] uppercase tracking-wide text-muted-foreground">
                    {t('common.references')}
                  </span>
                  {message.citations?.map((citation, index) => (
                    <Badge
                      key={`${citation.id}-${index}`}
                      variant="outline"
                      className="max-w-[220px] truncate text-[10px]"
                      title={citation.title || citation.id}
                    >
                      {index + 1}. {citation.title || citation.id}
                    </Badge>
                  ))}
                </div>
              )}
            </>
          ) : (
            <p className="text-sm break-all">{message.content}</p>
          )}
        </div>
        {message.type === 'ai' && onExplainSelection && onNewChatFromSelection && (
          <SelectionToolbar
            containerRef={selectionRef}
            onAsk={(text) => onExplainSelection(text, message.content)}
            onNewChat={onNewChatFromSelection}
          />
        )}
        {message.type === 'ai' && (
          <MessageActions
            content={message.content}
            notebookId={notebookId}
            readOnly={readOnly}
            onRegenerate={
              onRegenerateMessage ? () => onRegenerateMessage(message) : undefined
            }
          />
        )}
        {message.type === 'human' && onEditMessage && (
          <div className="flex justify-end">
            <MessageActions
              content={message.content}
              readOnly={readOnly}
              onEdit={() => onEditMessage(message)}
            />
          </div>
        )}
        {messageExtras?.(message)}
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
