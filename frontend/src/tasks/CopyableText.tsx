import { useRef, useState } from 'react'
import { copyText, type CopyOutcome } from '../copyText'

/** Text to take elsewhere, such as a command or a path, with a button to copy it. */
export function CopyableText({ text, copyLabel }: { text: string; copyLabel: string }) {
  const code = useRef<HTMLElement>(null)
  const [outcome, setOutcome] = useState<CopyOutcome | null>(null)

  function copy() {
    void copyText(text, code.current).then(setOutcome)
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4 }}>
      <code
        ref={code}
        style={{ userSelect: 'all', overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}
      >
        {text}
      </code>
      <button type="button" aria-label={copyLabel} onClick={copy}>
        {outcome === 'copied' ? 'Copied' : 'Copy'}
      </button>
      {outcome === 'failed' && <small role="status">Could not copy. Copy the selected text.</small>}
    </div>
  )
}
