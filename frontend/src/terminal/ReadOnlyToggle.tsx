import { Icon } from '../icons'
import { IconButton } from '../IconButton'

/**
 * Switches a Terminal between interactive and read-only, and says when it is the latter. With
 * `warningOnly`, it only says so, with no switch. With `icon`, for the phone layout, the switch is
 * a lock that is filled while on, and the warning is shortened to the lock and "Read-only", the
 * sentence being left to assistive technology.
 */
export function ReadOnlyToggle({
  readOnly,
  disabled,
  onChange,
  warningOnly = false,
  icon = false,
}: {
  readOnly: boolean
  disabled: boolean
  onChange: (readOnly: boolean) => void
  warningOnly?: boolean
  icon?: boolean
}) {
  if (icon) {
    if (warningOnly) {
      return readOnly ? (
        <strong role="status" className="read-only-warning read-only-on">
          <Icon name="lock" />
          <span aria-hidden="true">Read-only</span>
          <span className="sr-only">Read-only: typing does nothing</span>
        </strong>
      ) : null
    }
    return (
      <>
        <IconButton
          icon={readOnly ? 'lock' : 'unlock'}
          label="Read-only"
          detail={readOnly ? 'Typing does nothing' : null}
          pressed={readOnly}
          disabled={disabled}
          onClick={() => onChange(!readOnly)}
        />
        {readOnly && (
          <span role="status" className="sr-only read-only-on">
            Read-only: typing does nothing
          </span>
        )}
      </>
    )
  }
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
