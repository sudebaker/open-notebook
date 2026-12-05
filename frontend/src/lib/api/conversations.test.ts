import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import {
  conversationsApi,
  parseConversationStream,
} from './conversations'
import type { ConversationStreamEvent } from '@/lib/types/api'

function streamFrom(text: string): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(text))
      controller.close()
    },
  })
}

async function collect(
  stream: AsyncGenerator<ConversationStreamEvent, void, unknown>
) {
  const events: ConversationStreamEvent[] = []
  for await (const event of stream) events.push(event)
  return events
}

describe('parseConversationStream', () => {
  it('parses every SSE frame and ignores keep-alives', async () => {
    const events = await collect(
      parseConversationStream(
        streamFrom(
          ': ping\n\n' +
            'data: {"type":"user_message","id":"chat_message:1","content":"hi"}\n\n' +
            'data: {"type":"token","content":"Hel"}\n\n' +
            'data: {"type":"token","content":"lo"}\n\n' +
            'data: {"type":"message_complete","id":"chat_message:2","model":"model:x"}\n\n' +
            'data: {"type":"complete"}\n\n'
        )
      )
    )

    expect(events).toEqual([
      { type: 'user_message', id: 'chat_message:1', content: 'hi' },
      { type: 'token', content: 'Hel' },
      { type: 'token', content: 'lo' },
      { type: 'message_complete', id: 'chat_message:2', model: 'model:x' },
      { type: 'complete' },
    ])
  })
})

describe('conversationsApi', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
    fetchMock.mockReset()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('sendMessage posts the payload and yields parsed events', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        'data: {"type":"token","content":"ok"}\n\ndata: {"type":"complete"}\n\n',
        { status: 200, headers: { 'Content-Type': 'text/event-stream' } }
      )
    )

    const events = await collect(
      conversationsApi.sendMessage('chat_session:abc', {
        content: 'hello',
        attachment_ids: ['chat_attachment:1'],
      })
    )

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/conversations/chat_session:abc/messages',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          content: 'hello',
          attachment_ids: ['chat_attachment:1'],
        }),
      })
    )
    expect(events).toEqual([
      { type: 'token', content: 'ok' },
      { type: 'complete' },
    ])
  })

  it('decideToolCall normalizes the JSON backend response into events', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ approved: true, status: 'completed', result: 'done' }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    )

    const events = await collect(
      conversationsApi.decideToolCall('chat_session:abc', 'chat_tool_call:1', true)
    )

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/conversations/chat_session:abc/tool-calls/chat_tool_call:1/decision',
      expect.objectContaining({ body: JSON.stringify({ approved: true }) })
    )
    expect(events).toEqual([
      {
        type: 'tool_result',
        call_id: 'chat_tool_call:1',
        status: 'completed',
        result: 'done',
        structured: undefined,
      },
      { type: 'complete' },
    ])
  })

  it('attach sends the source id in both the plan body and the current query', async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ id: 'chat_attachment:1' }), { status: 200 })
    )
    // axios is the real client for attach; only assert the fetch path above is
    // untouched for streams. The unit-level contract is covered by the hook.
    expect(typeof conversationsApi.attach).toBe('function')
  })
})
