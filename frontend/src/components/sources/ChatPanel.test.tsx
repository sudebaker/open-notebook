import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { ChatPanel } from './ChatPanel'
import { conversationsApi } from '@/lib/api/conversations'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/hooks/use-modal-manager', () => ({
  useModalManager: () => ({ openModal: vi.fn() }),
}))

const modelDefaults = vi.hoisted(() => ({
  current: { default_chat_model: 'model:chat' } as { default_chat_model: string | null } | undefined,
}))

vi.mock('@/lib/hooks/use-models', () => ({
  useModelDefaults: () => ({ data: modelDefaults.current }),
}))

vi.mock('@/lib/api/conversations', () => ({
  conversationsApi: {
    explainSelection: vi.fn(),
  },
}))

// Keep the message-content deps light for this composer-focused test.
vi.mock('@/components/sources/MessageActions', () => ({
  MessageActions: ({
    onEdit,
    onRegenerate,
  }: {
    onEdit?: () => void
    onRegenerate?: () => void
  }) => (
    <div>
      {onEdit && (
        <button aria-label="chat.editMessage" onClick={onEdit} />
      )}
      {onRegenerate && (
        <button aria-label="chat.regenerate" onClick={onRegenerate} />
      )}
    </div>
  ),
}))

describe('ChatPanel composer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // jsdom does not implement scrollIntoView (used by the auto-scroll effect).
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
  })

  const getTextarea = () => screen.getByRole('textbox') as HTMLTextAreaElement

  // Sending without any chat model can only fail (#1403).
  it('does not send when no chat model is configured', () => {
    modelDefaults.current = { default_chat_model: null }
    const onSendMessage = vi.fn().mockResolvedValue(true)
    try {
      const { rerender } = render(
        <ChatPanel messages={[]} isStreaming={false} contextIndicators={null} onSendMessage={onSendMessage} />
      )
      fireEvent.change(getTextarea(), { target: { value: 'hello' } })

      const sendButton = screen.getByRole('button', { name: 'chat.send' })
      expect(sendButton).toBeDisabled()
      expect(screen.getByText('chat.noChatModel')).toBeInTheDocument()
      fireEvent.keyDown(getTextarea(), { key: 'Enter', ctrlKey: true, metaKey: true })
      expect(onSendMessage).not.toHaveBeenCalled()

      // A per-session override is enough
      rerender(
        <ChatPanel
          messages={[]}
          isStreaming={false}
          contextIndicators={null}
          onSendMessage={onSendMessage}
          modelOverride="model:override"
        />
      )
      expect(screen.getByRole('button', { name: 'chat.send' })).toBeEnabled()
    } finally {
      modelDefaults.current = { default_chat_model: 'model:chat' }
    }
  })

  it('sends the typed message and clears the input on send-button click', () => {
    const onSendMessage = vi.fn().mockResolvedValue(true)
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    fireEvent.change(textarea, { target: { value: '  hello world  ' } })

    const sendButton = screen.getByRole('button')
    fireEvent.click(sendButton)

    expect(onSendMessage).toHaveBeenCalledTimes(1)
    expect(onSendMessage).toHaveBeenCalledWith('hello world', undefined)
    expect(textarea.value).toBe('')
  })

  // The input used to be cleared before the send finished, so a failed send
  // lost the typed text (#1391).
  it('puts the message back in the input when sending fails', async () => {
    const onSendMessage = vi.fn().mockResolvedValue(false)
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    fireEvent.change(textarea, { target: { value: 'hello world' } })
    fireEvent.click(screen.getByRole('button'))

    expect(textarea.value).toBe('')
    await waitFor(() => expect(textarea.value).toBe('hello world'))
  })

  // The first send of a new chat leaves the input enabled while the session is
  // created, and a failure used to overwrite anything typed meanwhile (#1391).
  it('keeps text typed while a failed send was pending', async () => {
    let finishSend!: (sent: boolean) => void
    const onSendMessage = vi.fn(() => new Promise<boolean>(resolve => { finishSend = resolve }))
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    fireEvent.change(textarea, { target: { value: 'first message' } })
    fireEvent.click(screen.getByRole('button'))
    fireEvent.change(textarea, { target: { value: 'typed while pending' } })
    await act(async () => finishSend(false))

    expect(textarea.value).toBe('typed while pending')
  })

  it('sends on Cmd+Enter on macOS', () => {
    const uaSpy = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
      'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)'
    )
    const onSendMessage = vi.fn().mockResolvedValue(true)
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    fireEvent.change(textarea, { target: { value: 'via cmd' } })
    fireEvent.keyDown(textarea, { key: 'Enter', metaKey: true, ctrlKey: false })

    expect(onSendMessage).toHaveBeenCalledWith('via cmd', undefined)
    expect(textarea.value).toBe('')
    uaSpy.mockRestore()
  })

  it('sends on Ctrl+Enter on non-macOS', () => {
    const uaSpy = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
      'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
    )
    const onSendMessage = vi.fn().mockResolvedValue(true)
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    fireEvent.change(textarea, { target: { value: 'via ctrl' } })
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true, metaKey: false })

    expect(onSendMessage).toHaveBeenCalledWith('via ctrl', undefined)
    expect(textarea.value).toBe('')
    uaSpy.mockRestore()
  })

  it('does not send while streaming', () => {
    const onSendMessage = vi.fn()
    render(
      <ChatPanel
        messages={[]}
        isStreaming={true}
        contextIndicators={null}
        onSendMessage={onSendMessage}
      />
    )

    const textarea = getTextarea()
    // Textarea is disabled while streaming, but the guard must also hold.
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true })

    expect(onSendMessage).not.toHaveBeenCalled()
  })
})

describe('ChatPanel sessions button', () => {  beforeEach(() => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
  })

  // Switching sessions mid-reply showed the old session's messages under the
  // new one (#1391), so the button waits until the reply is done.
  it('is disabled while a reply is streaming', () => {
    const props = {
      messages: [],
      contextIndicators: null,
      onSendMessage: vi.fn(),
      sessions: [],
      onSelectSession: vi.fn(),
      onCreateSession: vi.fn(),
      onDeleteSession: vi.fn(),
    }
    const { rerender } = render(<ChatPanel {...props} isStreaming={false} />)
    const sessionsButton = screen.getByRole('button', { name: /chat.sessions/ })
    expect(sessionsButton).toBeEnabled()

    rerender(<ChatPanel {...props} isStreaming={true} />)
    expect(sessionsButton).toBeDisabled()
  })
})

describe('ChatPanel shared workspace extensions', () => {
  beforeEach(() => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn()
    Object.defineProperty(Range.prototype, 'getBoundingClientRect', {
      configurable: true,
      value: () => ({
        top: 200,
        bottom: 220,
        left: 100,
        right: 220,
        width: 120,
        height: 20,
        x: 100,
        y: 200,
        toJSON: () => ({}),
      }),
    })
  })

  afterEach(() => {
    Reflect.deleteProperty(Range.prototype, 'getBoundingClientRect')
    window.getSelection()?.removeAllRanges()
  })

  const selectText = (text: string) => {
    const node = screen.getByText(text)
    const range = document.createRange()
    range.selectNodeContents(node)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
    fireEvent.mouseUp(node)
  }

  // The toolbar appears on a timeout after mouse-up; give it a chance before
  // asserting that nothing shows up.
  const settle = () => new Promise((resolve) => setTimeout(resolve, 50))

  const baseProps = {
    messages: [],
    isStreaming: false,
    contextIndicators: null,
    onSendMessage: vi.fn().mockResolvedValue(true),
  }

  it('lists attachments with processing state and removes them', () => {
    const onRemoveAttachment = vi.fn()
    render(
      <ChatPanel
        {...baseProps}
        attachments={[
          {
            id: 'chat_attachment:1',
            source_id: 'source:1',
            kind: 'file',
            mode: 'text',
            title: 'report.pdf',
            status: 'running',
          },
        ]}
        onRemoveAttachment={onRemoveAttachment}
      />
    )

    expect(screen.getByText('report.pdf')).toBeInTheDocument()
    expect(screen.getByText('common.processing')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /common.remove/ }))
    expect(onRemoveAttachment).toHaveBeenCalledWith('chat_attachment:1')
  })

  it('renders a pending MCP call with approve and reject actions', () => {
    const onToolDecision = vi.fn()
    render(
      <ChatPanel
        {...baseProps}
        toolCall={{
          id: 'chat_tool_call:1',
          tool: 'web_scraper',
          arguments: { url: 'https://example.com' },
          status: 'pending',
        }}
        onToolDecision={onToolDecision}
      />
    )

    expect(screen.getByText('chat.mcpApprovalTitle')).toBeInTheDocument()
    expect(screen.getByText('web_scraper')).toBeInTheDocument()
    expect(screen.getByText(/example.com/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /chat.approveTool/ }))
    expect(onToolDecision).toHaveBeenCalledWith('chat_tool_call:1', true)

    fireEvent.click(screen.getByRole('button', { name: /chat.rejectTool/ }))
    expect(onToolDecision).toHaveBeenCalledWith('chat_tool_call:1', false)
  })

  it('hides the composer and shows a read-only notice for shared conversations', () => {
    render(<ChatPanel {...baseProps} readOnly />)

    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(screen.getByText('chat.sharedReadOnly')).toBeInTheDocument()
  })

  it('offers edit on the latest human turn and regenerate on the latest AI turn', () => {
    const onEditMessage = vi.fn()
    const onRegenerateMessage = vi.fn()
    render(
      <ChatPanel
        {...baseProps}
        messages={[
          { id: 'm1', type: 'human', content: 'question' },
          { id: 'm2', type: 'ai', content: 'answer' },
        ]}
        onEditMessage={onEditMessage}
        onRegenerateMessage={onRegenerateMessage}
      />
    )

    expect(screen.getAllByRole('button', { name: 'chat.editMessage' })).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'chat.editMessage' }))
    expect(onEditMessage).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'm1' })
    )

    fireEvent.click(screen.getByRole('button', { name: 'chat.regenerate' }))
    expect(onRegenerateMessage).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'm2' })
    )
  })

  it('uses mode-neutral copy for the global model chat', () => {
    render(
      <ChatPanel
        messages={[]}
        isStreaming={false}
        contextIndicators={null}
        onSendMessage={vi.fn()}
        contextType="model"
      />
    )

    expect(screen.getByText('chat.startConversationModel')).toBeInTheDocument()
    expect(screen.getByPlaceholderText(/chat.sendPlaceholderModel/)).toBeInTheDocument()
    expect(screen.queryByText('chat.startConversationSource')).not.toBeInTheDocument()
  })

  it('renders the follow-up suggestions and sends one on click', () => {
    const onSendMessage = vi.fn().mockResolvedValue(true)
    render(
      <ChatPanel
        {...baseProps}
        onSendMessage={onSendMessage}
        suggestions={['What is X?', 'Why does it matter?', 'How is it measured?']}
      />
    )

    expect(screen.getByText('chat.suggestedQuestions')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Why does it matter?' }))
    expect(onSendMessage).toHaveBeenCalledWith('Why does it matter?')
  })

  it('explains a selection from an assistant answer in a dialog', async () => {
    vi.mocked(conversationsApi.explainSelection).mockResolvedValue({
      answer: 'Detailed explanation.',
    })

    render(
      <ChatPanel
        {...baseProps}
        currentSessionId="chat_session:1"
        messages={[
          { id: 'm1', type: 'human', content: 'Question' },
          {
            id: 'm2',
            type: 'ai',
            content: 'The answer text',
            status: 'complete',
          },
        ]}
        onNewChatFromSelection={vi.fn()}
      />
    )

    selectText('The answer text')
    fireEvent.click(
      await screen.findByRole('button', { name: /chat.askAboutSelection/ })
    )

    expect(await screen.findByText('Detailed explanation.')).toBeInTheDocument()
    expect(conversationsApi.explainSelection).toHaveBeenCalledWith(
      'chat_session:1',
      { selection: 'The answer text', message: 'The answer text' }
    )
  })

  it('does not offer selection actions for a user message', async () => {
    render(
      <ChatPanel
        {...baseProps}
        currentSessionId="chat_session:1"
        messages={[
          { id: 'm1', type: 'human', content: 'Question' },
          {
            id: 'm2',
            type: 'ai',
            content: 'The answer text',
            status: 'complete',
          },
        ]}
        onNewChatFromSelection={vi.fn()}
      />
    )

    selectText('Question')
    await settle()
    expect(screen.queryByRole('toolbar')).toBeNull()
  })

  it('hides selection actions in a read-only conversation', async () => {
    render(
      <ChatPanel
        {...baseProps}
        readOnly
        currentSessionId="chat_session:1"
        messages={[
          {
            id: 'm1',
            type: 'ai',
            content: 'The answer text',
            status: 'complete',
          },
        ]}
        onNewChatFromSelection={vi.fn()}
      />
    )

    selectText('The answer text')
    await settle()
    expect(screen.queryByRole('toolbar')).toBeNull()
  })

  it('hides selection actions while the answer is streaming', async () => {
    render(
      <ChatPanel
        {...baseProps}
        isStreaming
        currentSessionId="chat_session:1"
        messages={[
          {
            id: 'm1',
            type: 'ai',
            content: 'The answer text',
            status: 'complete',
          },
        ]}
        onNewChatFromSelection={vi.fn()}
      />
    )

    selectText('The answer text')
    await settle()
    expect(screen.queryByRole('toolbar')).toBeNull()
  })
})
