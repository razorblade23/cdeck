import { useEffect, useRef, type CSSProperties } from 'react'
import { useDialogProps } from '../dialogProps'
import { useNarrowScreen } from '../layout'
import { useBackToClose } from '../navigation'

type Props = {
  /** The names of the Starter skills to offer, none twice. */
  skills: string[]
  /** Start with the skill of this name, or, with null, with none. */
  onChoose: (skill: string | null) => void
  /** Start nothing. */
  onCancel: () => void
}

/** Which Starter skill, if any, is to open the new conversation. One tap on a choice Starts. */
export function StarterSkillDialog({ skills, onChoose, onCancel }: Props) {
  const narrow = useNarrowScreen()
  const { className, style } = useDialogProps('10%')
  useBackToClose(onCancel)
  // Cancel is focused, so that a stray Enter starts nothing. Without scrolling to it, so that a
  // dialog taller than the window opens at its top.
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => cancel.current?.focus({ preventScroll: true }), [])
  // In the phone layout, big enough to tap.
  const buttonStyle: CSSProperties = {
    minHeight: narrow ? '2.75rem' : undefined,
    overflowWrap: 'anywhere',
  }

  return (
    <dialog
      open
      aria-label="Starter skill"
      className={className}
      // However many skills there are, they stay within the window.
      style={{ ...(!narrow && { maxHeight: '80%', overflowY: 'auto' }), ...style }}
    >
      <div style={{ display: 'grid', gap: 8 }}>
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Start with a skill?</h2>
        <button type="button" onClick={() => onChoose(null)} style={buttonStyle}>
          No skill
        </button>
        {labelled(skills).map(({ name, label }) => (
          <button key={name} type="button" onClick={() => onChoose(name)} style={buttonStyle}>
            {label}
          </button>
        ))}
        <button
          ref={cancel}
          type="button"
          onClick={onCancel}
          style={{ ...buttonStyle, marginTop: 8 }}
        >
          Cancel
        </button>
      </div>
    </dialog>
  )
}

/**
 * The skills in the order of their labels. A label is the short name, without the plugin's
 * (`plugin:skill`), unless two would look the same: those show their whole names.
 */
function labelled(names: string[]): { name: string; label: string }[] {
  const short = (name: string) => name.slice(name.lastIndexOf(':') + 1) || name
  const shorts = names.map(short)
  return names
    .map((name, i) => ({
      name,
      label: shorts.indexOf(shorts[i]) === shorts.lastIndexOf(shorts[i]) ? shorts[i] : name,
    }))
    .sort((a, b) => a.label.localeCompare(b.label))
}
