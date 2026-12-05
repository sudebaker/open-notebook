import { conversationsApi } from '@/lib/api/conversations'

function safeFilename(title: string) {
  return (
    title
      .replace(/[^\w\- ]+/g, '')
      .trim()
      .replace(/\s+/g, '-') || 'conversation'
  )
}

/** Export a conversation and trigger the browser download. */
export async function downloadConversationMarkdown(
  conversationId: string,
  title: string
) {
  const markdown = await conversationsApi.exportMarkdown(conversationId)
  const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${safeFilename(title)}.md`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
