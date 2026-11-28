import { useRef, useState } from 'react'

/** Text to take elsewhere, such as a command or a path, with a button to copy it. */
export function CopyableText({ text, copyLabel }: { text: string; copyLabel: string }) {
  const code = useRef<HTMLElement>(null)
  const [outcome, setOutcome] = useState<'copied' | 'failed' | null>(null)

  function copy() {
    // Selected first: the fallback copies the selection, and so can the user should copying fail.
    if (code.current) window.getSelection()?.selectAllChildren(code.current)
    // Only a secure context (https or localhost) has navigator.clipboard. Over plain http, as on
    // a Tailscale address, the older copy command still works.
    if (!window.isSecureContext) {
      setOutcome(document.execCommand('copy') ? 'copied' : 'failed')
      return
    }
    void navigator.clipboard.writeText(text).then(
      () => setOutcome('copied'),
      () => setOutcome('failed'),
    )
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
