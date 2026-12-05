'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { useTranslation } from '@/lib/hooks/use-translation'
import { AppShell } from '@/components/layout/AppShell'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Label } from '@/components/ui/label'
import { Checkbox } from '@/components/ui/checkbox'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Search, ChevronDown, AlertCircle, MessageCircle } from 'lucide-react'
import { useSearch } from '@/lib/hooks/use-search'
import { useModelDefaults } from '@/lib/hooks/use-models'
import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { useNotebookSources } from '@/lib/hooks/use-sources'
import { useNotes } from '@/lib/hooks/use-notes'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { NotebookScopeSelector } from '@/components/search/NotebookScopeSelector'
import { ConversationWorkspace } from '@/components/conversations/ConversationWorkspace'
import { ContextToggle } from '@/components/common/ContextToggle'
import {
  computeNoteSelections,
  computeSourceSelections,
} from '@/lib/utils/source-context'
import { buildConversationContextConfig } from '@/lib/utils/conversation-context'
import type { ContextSelections } from '@/lib/types/notebook-context'

export default function SearchPage() {
  const { t } = useTranslation()
  // URL params
  const searchParams = useSearchParams()
  const urlQuery = searchParams?.get('q') || ''
  const rawMode = searchParams?.get('mode')
  const urlMode = rawMode === 'search' ? 'search' : 'rag'

  // Tab state (controlled)
  const [activeTab, setActiveTab] = useState<'rag' | 'search'>(
    urlMode === 'search' ? 'search' : 'rag'
  )

  // Search state
  const [searchQuery, setSearchQuery] = useState(urlMode === 'search' ? urlQuery : '')
  const [searchType, setSearchType] = useState<'text' | 'vector'>('text')
  const [searchSources, setSearchSources] = useState(true)
  const [searchNotes, setSearchNotes] = useState(true)

  // Notebook scope shared by RAG (single notebook) and Search (multi, #574, #87)
  const [scopeNotebookIds, setScopeNotebookIds] = useState<string[]>([])
  const [ragNotebookId, setRagNotebookId] = useState('')
  const [ragDraft, setRagDraft] = useState(urlMode === 'rag' ? urlQuery : '')
  const [ragContextSelections, setRagContextSelections] = useState<ContextSelections>({
    sources: {},
    notes: {},
  })

  // Hooks
  const searchMutation = useSearch()
  const { data: modelDefaults, isLoading: modelsLoading } = useModelDefaults()
  const { openModal } = useModalManager()
  const { data: notebooks = [] } = useNotebooks(false)
  const ragSourcesQuery = useNotebookSources(ragNotebookId)
  const ragNotesQuery = useNotes(ragNotebookId)

  const hasEmbeddingModel = !!modelDefaults?.default_embedding_model

  // Track if we've already auto-triggered from URL params
  const hasAutoTriggeredRef = useRef(false)
  const lastUrlParamsRef = useRef({ q: '', mode: '' })

  const handleSearch = useCallback(() => {
    if (!searchQuery.trim()) return

    searchMutation.mutate({
      query: searchQuery,
      type: searchType,
      limit: 100,
      search_sources: searchSources,
      search_notes: searchNotes,
      minimum_score: 0.2,
      ...(scopeNotebookIds.length > 0 ? { notebook_ids: scopeNotebookIds } : {})
    })
  }, [searchQuery, searchType, searchSources, searchNotes, scopeNotebookIds, searchMutation])

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleSearch()
    }
  }

  // Seed the RAG context selections when the notebook's sources/notes load.
  useEffect(() => {
    setRagContextSelections((previous) => ({
      sources: computeSourceSelections(
        previous.sources,
        ragSourcesQuery.sources,
        'include'
      ),
      notes: computeNoteSelections(previous.notes, ragNotesQuery.data ?? [], 'include'),
    }))
  }, [ragSourcesQuery.sources, ragNotesQuery.data])

  const ragContextConfig = useMemo(
    () =>
      buildConversationContextConfig(
        ragSourcesQuery.sources,
        ragNotesQuery.data ?? [],
        ragContextSelections
      ),
    [ragSourcesQuery.sources, ragNotesQuery.data, ragContextSelections]
  )

  // Auto-trigger search when arriving with URL params. RAG only prefills the
  // draft: it requires an explicit notebook and a send.
  useEffect(() => {
    if (hasAutoTriggeredRef.current || !urlQuery) return
    if (urlMode === 'search' && modelsLoading) return

    if (urlMode === 'search') {
      handleSearch()
      hasAutoTriggeredRef.current = true
    } else {
      setRagDraft(urlQuery)
      hasAutoTriggeredRef.current = true
    }
  }, [urlQuery, urlMode, modelsLoading, handleSearch])

  // Handle URL param changes while on page (e.g., from command palette again)
  useEffect(() => {
    const currentQ = searchParams?.get('q') || ''
    const rawCurrentMode = searchParams?.get('mode')
    const currentMode = rawCurrentMode === 'search' ? 'search' : 'rag'

    if (currentQ !== lastUrlParamsRef.current.q || currentMode !== lastUrlParamsRef.current.mode) {
      lastUrlParamsRef.current = { q: currentQ, mode: currentMode }

      if (currentQ) {
        if (currentMode === 'search') {
          setSearchQuery(currentQ)
          setActiveTab('search')
          hasAutoTriggeredRef.current = false
        } else {
          setRagDraft(currentQ)
          setActiveTab('rag')
          hasAutoTriggeredRef.current = false
        }
      }
    }
  }, [searchParams])

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <h1 className="font-display text-xl md:text-2xl font-bold tracking-tight mb-4 md:mb-6">{t('navigation.ragAndSearch')}</h1>

        <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as 'rag' | 'search')} className="w-full space-y-6">
          <div className="space-y-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('searchPage.chooseAMode')}</p>
            <TabsList aria-label={t('common.accessibility.searchKB')} className="w-full max-w-xl">
              <TabsTrigger value="rag">
                <MessageCircle className="h-4 w-4" />
                {t('chat.modeRag')}
              </TabsTrigger>
              <TabsTrigger value="search">
                <Search className="h-4 w-4" />
                {t('searchPage.search')}
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="rag" className="mt-6">
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">{t('navigation.ragAndSearch')}</CardTitle>
                <p className="text-sm text-muted-foreground">
                  {t('searchPage.ragDesc')}
                </p>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="rag-notebook">{t('common.notebook')}</Label>
                  <select
                    id="rag-notebook"
                    aria-label={t('common.notebook')}
                    className="flex h-9 w-full max-w-md rounded-md border border-input bg-card px-3 py-1 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50"
                    value={ragNotebookId}
                    onChange={(event) => setRagNotebookId(event.target.value)}
                  >
                    <option value="">{t('chat.notebookRequired')}</option>
                    {notebooks.map((notebook) => (
                      <option key={notebook.id} value={notebook.id}>
                        {notebook.name}
                      </option>
                    ))}
                  </select>
                </div>

                {ragNotebookId && (
                  <>
                    <div className="space-y-2 rounded-lg border p-3">
                      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        {t('searchPage.ragContext')}
                      </p>
                      <div className="max-h-52 space-y-1.5 overflow-y-auto">
                        {ragSourcesQuery.isLoading || ragNotesQuery.isLoading ? (
                          <p className="flex items-center gap-2 text-xs text-muted-foreground">
                            <LoaderSpinner />
                            {t('common.loading')}
                          </p>
                        ) : ragSourcesQuery.sources.length === 0 &&
                          (ragNotesQuery.data?.length ?? 0) === 0 ? (
                          <p className="text-xs text-muted-foreground">
                            {t('searchPage.scopeNoNotebooks')}
                          </p>
                        ) : (
                          <>
                            {ragSourcesQuery.sources.map((source) => (
                              <div
                                key={source.id}
                                className="flex items-center justify-between gap-2 rounded-md px-1 py-0.5 text-xs"
                              >
                                <span className="truncate">
                                  {source.title || t('sources.untitledSource')}
                                </span>
                                <ContextToggle
                                  mode={ragContextSelections.sources[source.id] ?? 'off'}
                                  hasInsights={source.insights_count > 0}
                                  onChange={(mode) =>
                                    setRagContextSelections((previous) => ({
                                      ...previous,
                                      sources: { ...previous.sources, [source.id]: mode },
                                    }))
                                  }
                                />
                              </div>
                            ))}
                            {(ragNotesQuery.data ?? []).map((note) => (
                              <div
                                key={note.id}
                                className="flex items-center justify-between gap-2 rounded-md px-1 py-0.5 text-xs"
                              >
                                <span className="truncate">
                                  {note.title || t('sources.untitledNote')}
                                </span>
                                <ContextToggle
                                  mode={ragContextSelections.notes[note.id] ?? 'off'}
                                  onChange={(mode) =>
                                    setRagContextSelections((previous) => ({
                                      ...previous,
                                      notes: {
                                        ...previous.notes,
                                        [note.id]: mode,
                                      },
                                    }))
                                  }
                                />
                              </div>
                            ))}
                          </>
                        )}
                      </div>
                    </div>

                    <div className="h-[62vh] min-h-[420px]">
                      <ConversationWorkspace
                        mode="rag"
                        notebookId={ragNotebookId}
                        contextConfig={ragContextConfig}
                        initialInput={ragDraft}
                      />
                    </div>
                  </>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="search" className="mt-6">
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">{t('searchPage.search')}</CardTitle>
                <p className="text-sm text-muted-foreground">
                  {t('searchPage.searchDesc')}
                </p>
              </CardHeader>
              <CardContent className="space-y-4">
                {/* Search Input */}
                <div className="space-y-2">
                  <Label htmlFor="search-query" className="sr-only">
                    {t('searchPage.search')}
                  </Label>
                  <div className="flex flex-col sm:flex-row gap-2">
                    <Input
                      id="search-query"
                      name="search-query"
                      placeholder={t('searchPage.enterSearchPlaceholder')}
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      onKeyPress={handleKeyPress}
                      disabled={searchMutation.isPending}
                      className="flex-1"
                      aria-label={t('common.accessibility.enterSearch')}
                      autoComplete="off"
                    />
                    <Button
                      onClick={handleSearch}
                      disabled={searchMutation.isPending || !searchQuery.trim()}
                      aria-label={t('common.accessibility.searchKBBtn')}
                      className="w-full sm:w-auto"
                    >
                      {searchMutation.isPending ? (
                        <LoadingSpinner size="sm" />
                      ) : (
                        <Search className="h-4 w-4 mr-2" />
                      )}
                      {t('searchPage.search')}
                    </Button>
                  </div>
                  <p className="text-xs text-muted-foreground">{t('searchPage.pressToSearch')}</p>
                  {searchType === 'vector' ? (
                    <p className="text-xs text-muted-foreground">{t('searchPage.searchCoverageVector')}</p>
                  ) : (
                    <p className="text-xs text-muted-foreground">{t('searchPage.searchCoverageText')}</p>
                  )}
                </div>

                {/* Search Options */}
                <div className="space-y-4">
                  {/* Notebook scope */}
                  <NotebookScopeSelector
                    selectedIds={scopeNotebookIds}
                    onChange={setScopeNotebookIds}
                    disabled={searchMutation.isPending}
                  />

                  {/* Search Type */}
                  <div className="space-y-2" role="group" aria-labelledby="search-type-label">
                    <span id="search-type-label" className="text-sm font-medium leading-none">{t('searchPage.searchType')}</span>
                    {!hasEmbeddingModel && (
                      <div className="flex items-center gap-2 text-sm text-warn">
                        <AlertCircle className="h-4 w-4" />
                        <span>{t('searchPage.vectorSearchWarning')}</span>
                      </div>
                    )}
                    <RadioGroup
                      name="search-type"
                      value={searchType}
                      onValueChange={(value: 'text' | 'vector') => setSearchType(value)}
                      disabled={modelsLoading || searchMutation.isPending}
                    >
                      <div className="flex items-center space-x-2">
                        <RadioGroupItem value="text" id="text" />
                        <Label htmlFor="text" className="font-normal cursor-pointer">
                          {t('searchPage.textSearch')}
                        </Label>
                      </div>
                      <div className="flex items-center space-x-2">
                        <RadioGroupItem
                          value="vector"
                          id="vector"
                          disabled={!hasEmbeddingModel || searchMutation.isPending}
                        />
                        <Label
                          htmlFor="vector"
                          className={`font-normal ${!hasEmbeddingModel ? 'text-muted-foreground cursor-not-allowed' : 'cursor-pointer'}`}
                        >
                          {t('searchPage.vectorSearch')}
                        </Label>
                      </div>
                    </RadioGroup>
                  </div>

                  {/* Search Locations */}
                  <div className="space-y-2" role="group" aria-labelledby="search-in-label">
                    <span id="search-in-label" className="text-sm font-medium leading-none">{t('searchPage.searchIn')}</span>
                    <div className="space-y-2">
                      <div className="flex items-center space-x-2">
                        <Checkbox
                          id="sources"
                          name="sources"
                          checked={searchSources}
                          onCheckedChange={(checked) => setSearchSources(checked as boolean)}
                          disabled={searchMutation.isPending}
                        />
                        <Label htmlFor="sources" className="font-normal cursor-pointer">
                          {t('searchPage.searchSources')}
                        </Label>
                      </div>
                      <div className="flex items-center space-x-2">
                        <Checkbox
                          id="notes"
                          name="notes"
                          checked={searchNotes}
                          onCheckedChange={(checked) => setSearchNotes(checked as boolean)}
                          disabled={searchMutation.isPending}
                        />
                        <Label htmlFor="notes" className="font-normal cursor-pointer">
                          {t('searchPage.searchNotes')}
                        </Label>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Search Results */}
                {searchMutation.data && (
                  <div className="mt-6 space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-medium">
                        {t('searchPage.resultsFound', { count: searchMutation.data.total_count })}
                      </h3>
                      <Badge variant="outline">{searchMutation.data.search_type === 'text' ? t('searchPage.textSearch') : t('searchPage.vectorSearch')}</Badge>
                    </div>

                    {searchMutation.data.results.length === 0 ? (
                      <Card>
                        <CardContent className="pt-6 text-center text-muted-foreground">
                          {t('searchPage.noResultsFor', { query: searchQuery })}
                        </CardContent>
                      </Card>
                    ) : (
                      <div className="space-y-2">
                        {searchMutation.data.results.map((result, index) => {
                          const [type, id] = result.id.split(':')
                          const modalType = type === 'source_insight' ? 'insight' : type as 'source' | 'note' | 'insight'

                          return (
                          <Card key={index} className="transition-shadow hover:shadow-lift">
                            <CardContent className="pt-4">
                              <div className="flex items-start justify-between gap-4">
                                <div className="flex-1">
                                  <button
                                    onClick={() => openModal(modalType, id)}
                                    className="text-primary hover:underline font-medium"
                                  >
                                    {result.title || t(type === 'note' ? 'sources.untitledNote' : 'sources.untitledSource')}
                                  </button>
                                  {/* Text search returns a raw BM25 score (it can be
                                      negative), which is not a relevance users can read. */}
                                  {(searchMutation.data.search_type !== 'text' || typeof result.similarity === 'number') && (
                                    <Badge variant="secondary" className="ml-2 font-mono text-[11px]">
                                      {result.final_score.toFixed(2)}
                                    </Badge>
                                  )}
                                </div>
                              </div>

                              {result.matches && result.matches.length > 0 && (
                                <Collapsible className="mt-3">
                                  <CollapsibleTrigger className="flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground">
                                    <ChevronDown className="h-4 w-4" />
                                    {t('searchPage.matches', { count: result.matches.length })}
                                  </CollapsibleTrigger>
                                  <CollapsibleContent className="mt-2 space-y-1">
                                    {result.matches.map((match, i) => (
                                      <div key={i} className="text-sm pl-6 py-1 border-l-2 border-muted">
                                        {match}
                                      </div>
                                    ))}
                                  </CollapsibleContent>
                                </Collapsible>
                              )}
                            </CardContent>
                          </Card>
                        )})}
                      </div>
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>
    </AppShell>
  )
}

function LoaderSpinner() {
  return <LoadingSpinner size="sm" />
}
