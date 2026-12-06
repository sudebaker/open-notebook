'use client'

import { useId, useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ImagePlus, Loader2, Paperclip, X } from 'lucide-react'
import { toast } from 'sonner'
import { sourcesApi } from '@/lib/api/sources'
import { conversationsApi } from '@/lib/api/conversations'
import { useSourceStatus } from '@/lib/hooks/use-sources'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type { ConversationAttachment } from '@/lib/types/api'

interface AttachmentPickerProps {
  sessionId: string
  notebookId?: string
  attachments: ConversationAttachment[]
  onAttached: (attachment: ConversationAttachment) => void
  onDetached?: (attachmentId: string) => void
  disabled?: boolean
}

function attachmentProcessing(status?: string | null) {
  return ['new', 'queued', 'running', 'processing', 'unknown'].includes(
    status ?? ''
  )
}

function AttachmentRow({
  attachment,
  disabled,
  onDetached,
}: {
  attachment: ConversationAttachment
  disabled?: boolean
  onDetached?: (attachmentId: string) => void
}) {
  const { t } = useTranslation()
  const { data: statusData } = useSourceStatus(attachment.source_id)
  const status = statusData?.status ?? attachment.status
  const processing = attachmentProcessing(status)
  const progress =
    typeof statusData?.processing_info?.progress === 'number'
      ? statusData.processing_info.progress
      : attachment.progress

  return (
    <div className="flex items-center gap-2 text-xs">
      <Paperclip className="h-3.5 w-3.5 text-muted-foreground" />
      <span className="truncate flex-1">
        {attachment.title || attachment.source_id}
      </span>
      {processing ? (
        <span className="flex items-center gap-1 text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" />
          {typeof progress === 'number'
            ? `${Math.round(progress)}%`
            : t('common.processing')}
        </span>
      ) : (
        <Badge variant="outline" className="text-[10px]">
          {attachment.mode === 'vision'
            ? t('chat.attachImages')
            : t('chat.attachFiles')}
        </Badge>
      )}
      {onDetached && !disabled && (
        <Button
          variant="ghost"
          size="sm"
          className="h-6 w-6 p-0"
          onClick={() => onDetached(attachment.id)}
          aria-label={`${t('common.remove')}: ${attachment.title || attachment.source_id}`}
        >
          <X className="h-3 w-3" />
        </Button>
      )}
    </div>
  )
}

export function AttachmentPicker({
  sessionId,
  notebookId,
  attachments,
  onAttached,
  onDetached,
  disabled = false,
}: AttachmentPickerProps) {
  const { t } = useTranslation()
  const [isUploading, setIsUploading] = useState(false)
  const fileInputId = useId()
  const imageInputId = useId()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const imageInputRef = useRef<HTMLInputElement>(null)

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    setIsUploading(true)
    try {
      for (const file of Array.from(files)) {
        const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
        const direct = ['png', 'jpg', 'jpeg', 'webp', 'gif', 'csv'].includes(extension)
        if (direct) {
          const attachment = await conversationsApi.uploadAttachment(
            sessionId,
            file,
            notebookId
          )
          onAttached(attachment)
          continue
        }
        const source = await sourcesApi.upload(file, notebookId)
        const attachment = await conversationsApi.attach(sessionId, source.id)
        onAttached({
          ...attachment,
          title: source.title,
          status: source.status,
        })
      }
    } catch (error) {
      const err = error as {
        response?: { data?: { detail?: string } }
        message?: string
      }
      toast.error(
        getApiErrorMessage(
          err.response?.data?.detail || err.message,
          (key) => t(key),
          'sources.failedToUploadFile'
        )
      )
    } finally {
      setIsUploading(false)
    }
  }

  return (
    <div className="border-t px-4 py-2 space-y-2">
      <div className="flex items-center gap-2">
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
          size="sm"
          className="h-7 px-2 text-xs"
          onClick={() => fileInputRef.current?.click()}
          disabled={disabled || isUploading}
        >
          {isUploading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Paperclip className="h-3.5 w-3.5" />
          )}
          {t('chat.attachFiles')}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs"
          onClick={() => imageInputRef.current?.click()}
          disabled={disabled || isUploading}
        >
          <ImagePlus className="h-3.5 w-3.5" />
          {t('chat.attachImages')}
        </Button>
      </div>

      {attachments.length > 0 && (
        <div className="space-y-1.5">
          {attachments.map((attachment) => (
            <AttachmentRow
              key={attachment.id}
              attachment={attachment}
              disabled={disabled}
              onDetached={onDetached}
            />
          ))}
        </div>
      )}
    </div>
  )
}
