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
  chat: (controls: ReactNode) => ReactNode
  sourcesPanel: ReactNode
  notesPanel: ReactNode
}

/**
 * Chat-first notebook workspace: the chat always gets the full width; the
 * Sources and Notes panels open over it, one at a time. The panel toggles are
 * injected into the chat header so no separate toolbar spends vertical space.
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

  const controls = (
    <div className="flex items-center gap-1">
      <Button
        variant={activePanel === 'sources' ? 'secondary' : 'ghost'}
        size="sm"
        className="gap-2"
        onClick={() => togglePanel('sources')}
        aria-haspopup="dialog"
        aria-expanded={activePanel === 'sources'}
        aria-controls={
          activePanel === 'sources' ? 'notebook-sources-panel' : undefined
        }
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
        aria-haspopup="dialog"
        aria-expanded={activePanel === 'notes'}
        aria-controls={
          activePanel === 'notes' ? 'notebook-notes-panel' : undefined
        }
      >
        <StickyNote className="h-4 w-4" />
        {t('common.notes')}
        <Badge variant="secondary">{notesCount}</Badge>
      </Button>
    </div>
  )

  return (
    <div className="relative min-h-0 flex-1">
      {chat(controls)}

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
        side="left"
        title={t('common.notes')}
        count={notesCount}
        onClose={() => setActivePanel(null)}
      >
        {notesPanel}
      </WorkspacePanel>
    </div>
  )
}
