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
import { Badge } from '@/components/ui/badge'
import { UserPlus, X } from 'lucide-react'
import { toast } from 'sonner'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  useRevokeShare,
  useShareConversation,
} from '@/lib/hooks/use-conversations'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

interface ShareConversationDialogProps {
  conversationId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  initialRecipients?: string[]
}

export function ShareConversationDialog({
  conversationId,
  open,
  onOpenChange,
  initialRecipients = [],
}: ShareConversationDialogProps) {
  const { t } = useTranslation()
  const share = useShareConversation(conversationId)
  const revoke = useRevokeShare(conversationId)
  const [username, setUsername] = useState('')
  const [recipients, setRecipients] = useState<string[]>(initialRecipients)

  const handleShare = async () => {
    const target = username.trim()
    if (!target) return
    try {
      await share.mutateAsync(target)
      setRecipients((prev) =>
        prev.includes(target) ? prev : [...prev, target]
      )
      setUsername('')
      toast.success(t('common.success'))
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

  const handleRevoke = async (target: string) => {
    try {
      await revoke.mutateAsync(target)
      setRecipients((prev) => prev.filter((item) => item !== target))
      toast.success(t('common.success'))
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

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[460px]">
        <DialogHeader>
          <DialogTitle>{t('chat.share')}</DialogTitle>
          <DialogDescription>{t('chat.shareUsername')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-2">
          <Label htmlFor="share-username">{t('chat.shareUsername')}</Label>
          <div className="flex gap-2">
            <Input
              id="share-username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder={t('chat.shareUsername')}
              autoComplete="off"
              onKeyDown={(event) => {
                if (event.key === 'Enter') handleShare()
              }}
            />
            <Button
              onClick={handleShare}
              disabled={!username.trim() || share.isPending}
            >
              <UserPlus className="h-4 w-4" />
              {t('chat.share')}
            </Button>
          </div>
        </div>

        {recipients.length > 0 && (
          <div className="space-y-2">
            <div className="flex flex-wrap gap-1">
              {recipients.map((recipient) => (
                <Badge key={recipient} variant="secondary" className="gap-1">
                  {recipient}
                  <button
                    type="button"
                    className="rounded-full p-0.5 hover:bg-muted"
                    onClick={() => handleRevoke(recipient)}
                    aria-label={`${t('common.remove')}: ${recipient}`}
                    disabled={revoke.isPending}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </Badge>
              ))}
            </div>
          </div>
        )}

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.close')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
