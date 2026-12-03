'use client'

import { ReactNode, useState } from 'react'
import { FileText, StickyNote } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useTranslation } from '@/lib/hooks/use-translation'

import { WorkspacePanel } from './WorkspacePanel'

type WorkspacePanelId = 'sources' | 'notes'

interface ChatWorkspaceProps {
  sourcesCount: number
  notesCount: number
  chat: ReactNode
  sourcesPanel: ReactNode
  notesPanel: ReactNode
}

/**
 * Chat-first notebook workspace: the chat always gets the full width; the
 * Sources and Notes panels open over it, one at a time.
 */
export function ChatWorkspace({
  sourcesCount,
  notesCount,
  chat,
  sourcesPanel,
  notesPanel,
}: ChatWorkspaceProps) {
  const { t } = useTranslation()
  const [activePanel, setActivePanel] = useState<WorkspacePanelId | null>(null)

  const togglePanel = (panel: WorkspacePanelId) => {
    setActivePanel((current) => (current === panel ? null : panel))
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <Button
          variant={activePanel === 'sources' ? 'secondary' : 'ghost'}
          size="sm"
          className="gap-2"
          onClick={() => togglePanel('sources')}
          aria-expanded={activePanel === 'sources'}
          aria-controls="notebook-sources-panel"
        >
          <FileText className="h-4 w-4" />
          {t('navigation.sources')}
          <Badge variant="secondary">{sourcesCount}</Badge>
        </Button>
        <Button
          variant={activePanel === 'notes' ? 'secondary' : 'ghost'}
          size="sm"
          className="gap-2"
          onClick={() => togglePanel('notes')}
          aria-expanded={activePanel === 'notes'}
          aria-controls="notebook-notes-panel"
        >
          <StickyNote className="h-4 w-4" />
          {t('common.notes')}
          <Badge variant="secondary">{notesCount}</Badge>
        </Button>
      </div>

      <div className="relative min-h-0 flex-1">
        {chat}

        <WorkspacePanel
          id="notebook-sources-panel"
          open={activePanel === 'sources'}
          side="left"
          title={t('navigation.sources')}
          count={sourcesCount}
          onClose={() => setActivePanel(null)}
        >
          {sourcesPanel}
        </WorkspacePanel>

        <WorkspacePanel
          id="notebook-notes-panel"
          open={activePanel === 'notes'}
          side="right"
          title={t('common.notes')}
          count={notesCount}
          onClose={() => setActivePanel(null)}
        >
          {notesPanel}
        </WorkspacePanel>
      </div>
    </div>
  )
}
