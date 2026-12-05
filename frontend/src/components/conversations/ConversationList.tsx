'use client'

import { useMemo, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Separator } from '@/components/ui/separator'
import {
  Download,
  MessageSquare,
  MoreVertical,
  Pin,
  PinOff,
  Plus,
  Search,
  Settings2,
  Trash2,
} from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Conversation } from '@/lib/types/api'

interface ConversationListProps {
  conversations: Conversation[]
  sharedConversations?: Conversation[]
  currentId?: string | null
  loading?: boolean
  onSelect: (id: string) => void
  onCreate: () => void
  onDelete?: (id: string) => void
  onTogglePin?: (conversation: Conversation) => void
  onOpenSettings?: (conversation: Conversation) => void
  onExport?: (conversation: Conversation) => void
  searchQuery?: string
  onSearchChange?: (query: string) => void
}

function ConversationRow({
  conversation,
  active,
  onSelect,
  onDelete,
  onTogglePin,
  onOpenSettings,
  onExport,
}: {
  conversation: Conversation
  active: boolean
  onSelect: (id: string) => void
  onDelete?: (id: string) => void
  onTogglePin?: (conversation: Conversation) => void
  onOpenSettings?: (conversation: Conversation) => void
  onExport?: (conversation: Conversation) => void
}) {
  const { t } = useTranslation()

  return (
    <div
      className={`group flex items-start gap-2 rounded-lg border p-2 cursor-pointer transition-colors ${
        active ? 'bg-primary/10 border-primary' : 'hover:bg-muted'
      }`}
      onClick={() => onSelect(conversation.id)}
      role="button"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') onSelect(conversation.id)
      }}
    >
      <MessageSquare className="h-4 w-4 mt-0.5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <p className="truncate text-sm font-medium">{conversation.title}</p>
          {conversation.pinned && <Pin className="h-3 w-3 shrink-0 text-gold" />}
        </div>
        <div className="mt-1 flex flex-wrap items-center gap-1">
          {conversation.folder && (
            <Badge variant="outline" className="text-[10px]">
              {conversation.folder}
            </Badge>
          )}
          {conversation.shared && (
            <Badge variant="secondary" className="text-[10px]">
              {t('chat.sharedReadOnly')}
            </Badge>
          )}
          {conversation.message_count > 0 && (
            <Badge variant="secondary" className="text-[10px]">
              {t('chat.messagesCount', { count: conversation.message_count })}
            </Badge>
          )}
        </div>
      </div>
      {!conversation.shared && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="h-6 w-6 p-0 opacity-60 group-hover:opacity-100"
              aria-label={t('common.actions')}
              onClick={(event) => event.stopPropagation()}
            >
              <MoreVertical className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" onClick={(event) => event.stopPropagation()}>
            {onOpenSettings && (
              <DropdownMenuItem onSelect={() => onOpenSettings(conversation)}>
                <Settings2 className="h-3.5 w-3.5" />
                {t('navigation.settings')}
              </DropdownMenuItem>
            )}
            {onExport && (
              <DropdownMenuItem onSelect={() => onExport(conversation)}>
                <Download className="h-3.5 w-3.5" />
                {t('chat.exportMarkdown')}
              </DropdownMenuItem>
            )}
            {onTogglePin && (
              <DropdownMenuItem onSelect={() => onTogglePin(conversation)}>
                {conversation.pinned ? (
                  <PinOff className="h-3.5 w-3.5" />
                ) : (
                  <Pin className="h-3.5 w-3.5" />
                )}
                {conversation.pinned ? t('chat.unpin') : t('chat.pin')}
              </DropdownMenuItem>
            )}
            {onDelete && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  variant="destructive"
                  onSelect={() => onDelete(conversation.id)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  {t('common.delete')}
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  )
}

export function ConversationList({
  conversations,
  sharedConversations = [],
  currentId,
  loading = false,
  onSelect,
  onCreate,
  onDelete,
  onTogglePin,
  onOpenSettings,
  onExport,
  searchQuery,
  onSearchChange,
}: ConversationListProps) {
  const { t } = useTranslation()
  const [localSearch, setLocalSearch] = useState('')
  const query = searchQuery ?? localSearch
  const setQuery = onSearchChange ?? setLocalSearch

  const ordered = useMemo(() => {
    return [...conversations].sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1
      return (b.updated || '').localeCompare(a.updated || '')
    })
  }, [conversations])

  return (
    <div className="flex h-full flex-col gap-3">
      <Button onClick={onCreate} className="w-full justify-start gap-2">
        <Plus className="h-4 w-4" />
        {t('chat.newConversation')}
      </Button>

      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t('chat.searchConversations')}
          aria-label={t('chat.searchConversations')}
          className="pl-8 h-9"
        />
      </div>

      <ScrollArea className="flex-1 min-h-0">
        <div className="space-y-1 pr-1">
          <p className="px-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            {t('chat.conversations')}
          </p>
          {loading ? (
            <p className="px-1 py-4 text-xs text-muted-foreground">
              {t('common.loading')}
            </p>
          ) : ordered.length === 0 ? (
            <p className="px-1 py-4 text-xs text-muted-foreground">
              {t('chat.noSessions')}
            </p>
          ) : (
            ordered.map((conversation) => (
              <ConversationRow
                key={conversation.id}
                conversation={conversation}
                active={conversation.id === currentId}
                onSelect={onSelect}
                onDelete={onDelete}
                onTogglePin={onTogglePin}
                onOpenSettings={onOpenSettings}
                onExport={onExport}
              />
            ))
          )}

          {sharedConversations.length > 0 && (
            <>
              <Separator className="my-3" />
              <p className="px-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                {t('chat.sharedWithMe')}
              </p>
              {sharedConversations.map((conversation) => (
                <ConversationRow
                  key={conversation.id}
                  conversation={{ ...conversation, shared: true }}
                  active={conversation.id === currentId}
                  onSelect={onSelect}
                />
              ))}
            </>
          )}
        </div>
      </ScrollArea>
    </div>
  )
}
