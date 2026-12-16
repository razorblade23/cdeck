import { CopyableText } from '../tasks/CopyableText'
import { problemParts } from './problemText'

/**
 * The message of an error of a Workflow file or of a failed Step, with its line breaks, and the
 * YAML it asks you to write in monospace with a button to copy it.
 */
export function ProblemText({ message }: { message: string }) {
  return (
    <span className="problem-text">
      {problemParts(message).map((part, index) =>
        part.kind === 'code' ? (
          <CopyableText key={index} text={part.text} copyLabel="Copy the YAML" />
        ) : (
          <span key={index} className="problem-line">
            {part.text}
          </span>
        ),
      )}
    </span>
  )
}
