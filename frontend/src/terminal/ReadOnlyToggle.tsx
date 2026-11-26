export const READ_ONLY_COLOUR = '#ffbf00'

/**
 * Switches a Terminal between interactive and read-only, and says when it is the latter. With
 * `warningOnly`, it only says so, with no switch.
 */
export function ReadOnlyToggle({
  readOnly,
  disabled,
  onChange,
  warningOnly = false,
}: {
  readOnly: boolean
  disabled: boolean
  onChange: (readOnly: boolean) => void
  warningOnly?: boolean
}) {
  return (
    <div
      style={{
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'flex-end',
        gap: '0 1rem',
        whiteSpace: 'nowrap',
      }}
    >
      {readOnly && (
        <strong role="status" style={{ color: READ_ONLY_COLOUR }}>
          Read-only: typing does nothing
        </strong>
      )}
      <label style={{ display: warningOnly ? 'none' : undefined }}>
        <input
          type="checkbox"
          checked={readOnly}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
        />{' '}
        Read-only
      </label>
    </div>
  )
}
