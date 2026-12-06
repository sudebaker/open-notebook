import { useRef } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SelectionToolbar } from './SelectionToolbar'

function Harness({
  onAsk,
  onNewChat,
}: {
  onAsk: (text: string) => void
  onNewChat: (text: string) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  return (
    <div>
      <div ref={ref}>Selectable answer text</div>
      <SelectionToolbar containerRef={ref} onAsk={onAsk} onNewChat={onNewChat} />
    </div>
  )
}

function selectAnswer() {
  const answer = screen.getByText('Selectable answer text')
  const range = document.createRange()
  range.selectNodeContents(answer)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
  fireEvent.mouseUp(answer)
}

describe('SelectionToolbar', () => {
  beforeEach(() => {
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

  it('offers to ask the model about the selected text', async () => {
    const onAsk = vi.fn()
    render(<Harness onAsk={onAsk} onNewChat={vi.fn()} />)

    selectAnswer()

    const ask = await screen.findByRole('button', {
      name: /chat.askAboutSelection/,
    })
    fireEvent.click(ask)
    expect(onAsk).toHaveBeenCalledWith('Selectable answer text')
  })

  it('offers to start a new chat with the selected text', async () => {
    const onNewChat = vi.fn()
    render(<Harness onAsk={vi.fn()} onNewChat={onNewChat} />)

    selectAnswer()

    const newChat = await screen.findByRole('button', {
      name: /chat.newChatFromSelection/,
    })
    fireEvent.click(newChat)
    expect(onNewChat).toHaveBeenCalledWith('Selectable answer text')
  })

  it('does not render for a selection outside the answer', async () => {
    render(
      <div>
        <p>Outside text</p>
        <Harness onAsk={vi.fn()} onNewChat={vi.fn()} />
      </div>
    )

    const outside = screen.getByText('Outside text')
    const range = document.createRange()
    range.selectNodeContents(outside)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
    fireEvent.mouseUp(outside)

    await waitFor(() => expect(screen.queryByRole('toolbar')).toBeNull())
  })
})
