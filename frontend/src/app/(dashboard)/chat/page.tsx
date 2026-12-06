'use client'

import { useState } from 'react'
import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogTitle,
} from '@/components/ui/dialog'
import { Menu } from 'lucide-react'
import { toast } from 'sonner'
import { ConversationList } from '@/components/conversations/ConversationList'
import { ConversationWorkspace } from '@/components/conversations/ConversationWorkspace'
import type { PendingConversationSettings } from '@/components/conversations/ConversationSettingsDialog'
import {
  useConversations,
  useCreateConversation,
  useSharedConversations,
} from '@/lib/hooks/use-conversations'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useQueryClient } from '@tanstack/react-query'
import { conversationsApi } from '@/lib/api/conversations'
import { downloadConversationMarkdown } from '@/lib/utils/conversation-export'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type { Conversation } from '@/lib/types/api'

export default function ChatPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [activeId, setActiveId] = useState<string | null>(null)
  const [pendingSettings, setPendingSettings] =
    useState<PendingConversationSettings | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [mobileListOpen, setMobileListOpen] = useState(false)

  const conversationsQuery = useConversations({
    mode: 'model',
    ...(searchQuery.trim() ? { q: searchQuery.trim() } : {}),
  })
  const sharedQuery = useSharedConversations()
  const createConversation = useCreateConversation()

  const conversations = conversationsQuery.data ?? []
  const sharedConversations = sharedQuery.data ?? []

  const handleCreate = async () => {
    try {
      const created = await createConversation.mutateAsync({
        mode: 'model',
        title: t('chat.newConversation'),
        ...(pendingSettings
          ? {
              system_prompt: pendingSettings.system_prompt,
              mcp_enabled: pendingSettings.mcp_enabled,
              mcp_tools: pendingSettings.mcp_tools,
            }
          : {}),
      })
      setPendingSettings(null)
      setActiveId(created.id)
      setMobileListOpen(false)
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
  }

  const handleSelect = (id: string) => {
    setActiveId(id)
    setMobileListOpen(false)
  }

  const handleTogglePin = async (conversation: Conversation) => {
    try {
      await conversationsApi.update(conversation.id, {
        pinned: !conversation.pinned,
      })
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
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

  const handleDelete = async (id: string) => {
    try {
      await conversationsApi.remove(id)
      if (id === activeId) setActiveId(null)
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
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

  const handleExport = async (conversation: Conversation) => {
    try {
      await downloadConversationMarkdown(conversation.id, conversation.title)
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

  const list = (
    <ConversationList
      conversations={conversations}
      sharedConversations={sharedConversations}
      currentId={activeId}
      loading={conversationsQuery.isLoading || sharedQuery.isLoading}
      onSelect={handleSelect}
      onCreate={handleCreate}
      onDelete={handleDelete}
      onTogglePin={handleTogglePin}
      onExport={handleExport}
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
    />
  )

  return (
    <AppShell>
      <div className="flex min-h-0 flex-1 flex-col p-3 md:p-6">
        <div className="mb-3 flex items-center justify-between md:hidden">
          <h1 className="font-display text-lg font-bold">{t('navigation.chat')}</h1>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setMobileListOpen(true)}
            className="gap-2"
          >
            <Menu className="h-4 w-4" />
            {t('chat.conversations')}
          </Button>
        </div>

        <div className="flex min-h-0 flex-1 gap-4">
          <aside className="hidden w-72 shrink-0 md:block">
            {list}
          </aside>

          <div className="min-w-0 flex-1">
            <ConversationWorkspace
              mode="model"
              conversationId={activeId}
              onSelectConversation={handleSelect}
              onCreated={(conversation) => setActiveId(conversation.id)}
              pendingSettings={pendingSettings}
              onPendingSettingsChange={setPendingSettings}
            />
          </div>
        </div>

        <Dialog open={mobileListOpen} onOpenChange={setMobileListOpen}>
          <DialogContent className="sm:max-w-[420px]">
            <DialogTitle>{t('chat.conversations')}</DialogTitle>
            {list}
          </DialogContent>
        </Dialog>
      </div>
    </AppShell>
  )
}
