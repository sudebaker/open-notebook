import type {
  NoteResponse,
  SourceListResponse,
} from '@/lib/types/api'
import type { ContextSelections } from '@/lib/types/notebook-context'
import type { ConversationContextConfig } from '@/lib/types/api'

/**
 * Translate the notebook's per-source/note context selections into the
 * `context_config` payload accepted by the conversation RAG runtime.
 */
export function buildConversationContextConfig(
  sources: SourceListResponse[],
  notes: NoteResponse[],
  selections: ContextSelections
): ConversationContextConfig {
  const config: ConversationContextConfig = { sources: {}, notes: {} }

  for (const source of sources) {
    const mode = selections.sources[source.id]
    config.sources[source.id] =
      mode === 'insights' ? 'insights' : mode === 'full' ? 'full content' : 'not in'
  }

  for (const note of notes) {
    const mode = selections.notes[note.id]
    config.notes[note.id] = mode === 'full' ? 'full content' : 'not in'
  }

  return config
}
