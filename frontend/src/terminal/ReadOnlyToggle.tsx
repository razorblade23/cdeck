import { Icon } from '../icons'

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
    <div className="read-only">
      {readOnly && (
        <strong role="status" className="read-only-warning">
          <Icon name="lock" />
          Read-only: typing does nothing
        </strong>
      )}
      <label className="read-only-switch" hidden={warningOnly}>
        <input
          type="checkbox"
          role="switch"
          className="switch"
          checked={readOnly}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
        />
        Read-only
      </label>
    </div>
  )
}
