import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { Callout, Panel } from '../page'
import { PRIORITIES, PRIORITY_WORDS, type Priority } from '../tasks/priority'
import { useAllWorkflows } from '../workflows/api'
import { pickerChoices } from '../workflows/trackRun'
import type { Project } from './api'
import { RowRefusal } from './RowRefusal'
import {
  addRule,
  canMoveRule,
  choicesWith,
  editRule,
  EFFORTS,
  mergeNote,
  moveRule,
  neverMatchLines,
  partAt,
  removeRule,
  ruleText,
  toggled,
  type RuleDraft,
} from './tracksEditor'

/**
 * The Tracks of Edit project: the Workflow of Triage, then the ordered rules that say which
 * Workflow each kind of Assessment runs. The first rule that matches a Task is its Track, so the
 * order is the policy. The fixed first rule (`human`) and the catch-all last can't be moved or
 * removed, and the catch-all's name and conditions can't change. The list is saved whole with
 * the form.
 * Whether a rule can never match is the backend's to say: it is shown from the saved list.
 */
export function TracksEditor(props: {
  project: Project
  triage: string
  onTriage: (workflow: string) => void
  rules: RuleDraft[]
  onChange: (rules: RuleDraft[]) => void
  /** The names of the Kinds the form now has, which a rule may name. */
  kindNames: string[]
  /** The names of the Areas the form now has, which a rule may name. */
  areaNames: string[]
  /** Let Runs merge without you as the form now has it, without which no tick counts. */
  mergeOn: boolean
  /** A refusal about the rule of this key, shown under it. */
  refused?: { key: number; message: string } | null
}) {
  const { project, rules, onChange } = props
  const all = useAllWorkflows()
  const note = mergeNote(rules, props.mergeOn)
  const loading = all.data === undefined
  const workflowSelect = (
    current: string,
    onPick: (workflow: string) => void,
    options: { none: string; human: boolean },
    label: string,
  ) => (
    <select
      aria-label={label}
      value={current}
      disabled={loading}
      onChange={(e) => onPick(e.target.value)}
    >
      {(current === '' || options.human) && <option value="">{options.none}</option>}
      {options.human && <option value="human">human (no Workflow)</option>}
      {pickerChoices(
        all.data ?? [],
        project.name,
        current === '' || current === 'human' ? null : current,
      ).map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
        </option>
      ))}
    </select>
  )
  return (
    <Panel
      id="project-tracks"
      icon="workflow"
      title="Tracks"
      description={
        <>
          <strong className="inline-action">
            <Icon name="play" />
            Run
          </strong>{' '}
          on a Card begins the Workflow of the first rule below that matches the Task&apos;s
          Assessment, or Triage while it has none. A rule whose Workflow is human runs none. A
          rule&apos;s Priority says which Queued Run gets a free place first.
        </>
      }
    >
      {project.track_pick_warning && (
        <Callout tone="danger" role="alert">
          <span style={{ whiteSpace: 'pre-line' }}>
            {project.track_pick_warning} Saving a changed pick clears this.
          </span>
        </Callout>
      )}
      {all.error && (
        <Callout tone="danger" role="alert">
          {all.error.message}
        </Callout>
      )}
      {neverMatchLines(project.tracks, project.tracks_never_match).map((line) => (
        <Callout key={line.place} tone="warning" role="status">
          As saved: {line.text} Move it above, or change either rule.
        </Callout>
      ))}
      <label className="field">
        <span className="field-label">Triage</span>
        {workflowSelect(
          props.triage,
          props.onTriage,
          {
            none: '(none: blocks Runs on a Task with no Assessment)',
            human: false,
          },
          'Triage Workflow',
        )}
        <span className="field-hint">
          The Workflow that assesses a Task that has no Assessment yet.
        </span>
      </label>
      {note &&
        (note.warning ? (
          <Callout tone="warning" role="status">
            {note.text}
          </Callout>
        ) : (
          <p className="field-hint">{note.text}</p>
        ))}
      <ol className="row-list track-rules">
        {rules.map((rule, place) => {
          const part = partAt(place, rules.length)
          return (
            <li key={rule.key} className="track-rule" data-part={part}>
              <div className="track-rule-head">
                {part === 'own' ? (
                  <label className="field track-rule-name">
                    <span className="field-label">Name</span>
                    <input
                      className="field-data"
                      value={rule.name}
                      onChange={(e) =>
                        onChange(editRule(rules, rule.key, { name: e.target.value }))
                      }
                      required
                    />
                  </label>
                ) : (
                  <span className="track-rule-name">
                    <span className="setting-label">{rule.name}</span>
                    <span className="field-optional">
                      {part === 'first' ? 'Fixed, first' : 'Fixed, catch-all, last'}
                    </span>
                  </span>
                )}
                {part === 'own' && (
                  <div className="row-actions">
                    <IconButton
                      icon="chevronUp"
                      label="Move up"
                      detail={
                        canMoveRule(rules, rule.key, -1)
                          ? rule.name
                          : 'It is the first rule you can move.'
                      }
                      disabled={!canMoveRule(rules, rule.key, -1)}
                      onClick={() => onChange(moveRule(rules, rule.key, -1))}
                    />
                    <IconButton
                      icon="chevronDown"
                      label="Move down"
                      detail={
                        canMoveRule(rules, rule.key, 1)
                          ? rule.name
                          : 'It is the last rule you can move.'
                      }
                      disabled={!canMoveRule(rules, rule.key, 1)}
                      onClick={() => onChange(moveRule(rules, rule.key, 1))}
                    />
                    <IconButton
                      icon="trash"
                      variant="danger"
                      label="Remove"
                      detail={rule.name}
                      onClick={() => onChange(removeRule(rules, rule.key))}
                    />
                  </div>
                )}
              </div>
              {part === 'own' ? (
                <>
                  <PartPicker
                    legend="Kinds"
                    choices={choicesWith(props.kindNames, rule.kinds)}
                    selected={rule.kinds}
                    onToggle={(value) =>
                      onChange(
                        editRule(rules, rule.key, {
                          kinds: toggled(rule.kinds, value),
                        }),
                      )
                    }
                  />
                  <PartPicker
                    legend="Efforts"
                    choices={choicesWith(EFFORTS, rule.efforts)}
                    selected={rule.efforts}
                    onToggle={(value) =>
                      onChange(
                        editRule(rules, rule.key, {
                          efforts: toggled(rule.efforts, value, EFFORTS),
                        }),
                      )
                    }
                  />
                  <PartPicker
                    legend="Areas"
                    choices={choicesWith(props.areaNames, rule.areas)}
                    selected={rule.areas}
                    empty="This Project has no Areas."
                    onToggle={(value) =>
                      onChange(
                        editRule(rules, rule.key, {
                          areas: toggled(rule.areas, value),
                        }),
                      )
                    }
                  />
                  <p className="field-hint">Leave a part empty to match anything in it.</p>
                </>
              ) : (
                <p className="muted track-rule-text">
                  {part === 'first'
                    ? 'Kind human, so work only you can do never goes to an Agent.'
                    : `Matches ${ruleText(rule)}: what no rule above matched.`}
                </p>
              )}
              {part === 'first' ? (
                <p className="track-rule-text">Workflow: human, which runs none.</p>
              ) : (
                <label className="field">
                  <span className="field-label">Workflow</span>
                  {workflowSelect(
                    rule.workflow,
                    (workflow) => onChange(editRule(rules, rule.key, { workflow })),
                    { none: '(none: blocks Runs on this Track)', human: true },
                    `Workflow of ${rule.name}`,
                  )}
                </label>
              )}
              {part !== 'first' && (
                <label className="field">
                  <span className="field-label">Priority</span>
                  <select
                    aria-label={`Priority of ${rule.name}`}
                    value={rule.priority}
                    onChange={(e) =>
                      onChange(
                        editRule(rules, rule.key, { priority: e.target.value as Priority }),
                      )
                    }
                  >
                    {PRIORITIES.map((level) => (
                      <option key={level} value={level}>
                        {PRIORITY_WORDS[level]}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {part !== 'first' && rule.workflow !== 'human' && (
                <label className="setting-row">
                  <span className="setting-text">
                    <span className="setting-label">Start when taken on</span>
                    <span className="setting-description">
                      The Workflow begins once a Task you take on is triaged. Off, the Task waits
                      for your Dispatch.
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    role="switch"
                    className="switch"
                    aria-label={`Start when taken on: ${rule.name}`}
                    checked={rule.startWhenTakenOn}
                    onChange={(e) =>
                      onChange(
                        editRule(rules, rule.key, { startWhenTakenOn: e.target.checked }),
                      )
                    }
                  />
                </label>
              )}
              <MayMerge
                rule={rule}
                onChange={(mergeWithoutYou) =>
                  onChange(editRule(rules, rule.key, { mergeWithoutYou }))
                }
              />
              {props.refused?.key === rule.key && <RowRefusal message={props.refused.message} />}
            </li>
          )
        })}
      </ol>
      <button type="button" className="panel-add" onClick={() => onChange(addRule(rules))}>
        <Icon name="plus" />
        Add a Track
      </button>
    </Panel>
  )
}

/** May merge without you (ADR-0088), which a Track that runs `human` can never have. */
function MayMerge(props: { rule: RuleDraft; onChange: (on: boolean) => void }) {
  const human = props.rule.workflow === 'human'
  return (
    <label className="setting-row">
      <span className="setting-text">
        <span className="setting-label">May merge without you</span>
        <span className="setting-description">
          {human
            ? 'A human Track runs no Workflow, so there is nothing to merge.'
            : 'A Run on a Task of this Track may merge its Pull request. Off, it waits for your review.'}
        </span>
      </span>
      <input
        type="checkbox"
        aria-label={`May merge without you: ${props.rule.name}`}
        checked={!human && props.rule.mergeWithoutYou}
        disabled={human}
        onChange={(e) => props.onChange(e.target.checked)}
      />
    </label>
  )
}

/** One part of a rule: the values it may take, each ticked or not. Nothing ticked matches anything. */
export function PartPicker(props: {
  legend: string
  choices: string[]
  selected: string[]
  onToggle: (value: string) => void
  empty?: string
  /** What nothing ticked means; a rule's part then matches anything. */
  unticked?: string
}) {
  return (
    <fieldset className="pick-part">
      <legend className="field-label">{props.legend}</legend>
      {props.choices.length === 0 ? (
        <span className="muted">{props.empty ?? 'None to choose from.'}</span>
      ) : (
        <div className="pick-list">
          {props.choices.map((choice) => (
            <label key={choice} className="pick-item">
              <input
                type="checkbox"
                checked={props.selected.includes(choice)}
                onChange={() => props.onToggle(choice)}
              />
              {choice}
            </label>
          ))}
        </div>
      )}
      {props.selected.length === 0 && props.choices.length > 0 && (
        <span className="field-hint">{props.unticked ?? 'Any'}</span>
      )}
    </fieldset>
  )
}
