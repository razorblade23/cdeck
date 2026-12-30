import { useState } from "react";
import { useDialogProps } from "../dialogProps";
import { DispatchModelPicker } from "../tasks/ModelPicker";
import { noteByWhom } from "../tasks/timeline";
import type { DispatchModel } from "../tasks/modelChoices";
import { openRun, useBackToClose } from "../navigation";
import { useDispatch, useSheet, useTrackRun, type ApprovedTaskText } from "./api";
import {
  closeDispatchSheet,
  useDispatchSheetTarget,
  type SheetTarget,
} from "./overlays";
import { keptModelsLine } from "./keepModel";
import { heldNote, mergeApprovalLine } from "./runSummary";
import { outlineRows } from "./stepLines";

/** The sheet that picking a Workflow opens, if one is open. */
export function DispatchSheetHost() {
  const target = useDispatchSheetTarget();
  if (!target) return null;
  return (
    <DispatchSheet
      key={`${target.taskId}:${target.workflowId}`}
      target={target}
    />
  );
}

/**
 * The Step outline of the Workflow and the text of the Issue that Dispatching approves, then
 * **Dispatch**. The text shown is exactly what is sent back, and the Run refuses to begin if the
 * Issue no longer says it.
 */
function DispatchSheet({ target }: { target: SheetTarget }) {
  const dialogProps = useDialogProps("10%");
  useBackToClose(closeDispatchSheet);
  const sheet = useSheet(target.taskId, target.workflowId);
  const byHand = useDispatch(target.taskId);
  const onTrack = useTrackRun(target.taskId);
  const dispatch = target.why === undefined ? byHand : onTrack;
  // Not remembered: each opening of the sheet starts at Default.
  const [model, setModel] = useState<DispatchModel | null>(null);

  function submit() {
    if (!sheet.data) return;
    const approved = sheet.data.approved ?? null;
    const done = {
      onSuccess: (run: { id: number }) => {
        closeDispatchSheet();
        openRun(run.id);
      },
    };
    if (target.why === undefined) {
      byHand.mutate({ workflowId: target.workflowId, approved, model }, done);
    } else {
      onTrack.mutate({ approved, model }, done);
    }
  }

  return (
    <dialog
      open
      aria-label="Dispatch a Workflow"
      {...dialogProps}
      style={{
        ...dialogProps.style,
        ...(dialogProps.className === undefined && {
          width: "min(36rem, calc(100% - 1rem))",
        }),
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="run-stack"
      >
        <h2 className="run-heading">
          {sheet.data?.name ?? "Workflow"} on “{target.taskTitle}”
        </h2>
        {sheet.isPending && <p>Reading…</p>}
        {sheet.error && <p role="alert">{sheet.error.message}</p>}
        {sheet.data && (
          <>
            {target.why !== undefined && (
              <p role="note" style={{ overflowWrap: "anywhere" }}>
                Runs <strong>{sheet.data.name}</strong>. Track: {target.why}
              </p>
            )}
            {sheet.data.description && (
              <p className="muted">{sheet.data.description}</p>
            )}
            <section aria-label="Steps" className="run-stack">
              <h3 className="run-heading">Steps</h3>
              <ol className="run-outline">
                {outlineRows(sheet.data.steps).map((row, index) => (
                  <li key={index} style={{ marginLeft: `${row.depth * 1}rem` }}>
                    {row.branch !== undefined ? (
                      <small className="muted">if {row.branch}</small>
                    ) : (
                      <>
                        <strong>{row.key}</strong>{" "}
                        <small className="muted">{row.type}</small>
                        {row.detail && (
                          <small className="run-detail"> {row.detail}</small>
                        )}
                      </>
                    )}
                  </li>
                ))}
              </ol>
            </section>
            {heldNote(sheet.data.held_by) && (
              <p role="note" className="muted">
                {heldNote(sheet.data.held_by)}
              </p>
            )}
            {mergeApprovalLine(sheet.data) && (
              <p role="note" className="warning">
                {mergeApprovalLine(sheet.data)}
              </p>
            )}
            <ApprovedText approved={sheet.data.approved} />
            <div className="run-stack">
              <DispatchModelPicker
                value={model}
                onChange={setModel}
                disabled={dispatch.isPending}
                agents={sheet.data.agents}
              />
              {keptModelsLine(model, sheet.data.keeps_model) && (
                <p role="note">
                  {keptModelsLine(model, sheet.data.keeps_model)}
                </p>
              )}
              <small className="muted">
                A chosen model is used by the Agent steps of its Agent, over the
                step’s own, unless the step keeps it; other Agents’ steps keep
                theirs.
                {target.why !== undefined &&
                  " It also reaches the follow-on Run after a Track change."}{" "}
                Default leaves each step its own.
              </small>
            </div>
          </>
        )}
        {dispatch.error && <p role="alert">{dispatch.error.message}</p>}
        <div className="run-row">
          <button
            type="submit"
            data-variant="primary"
            disabled={!sheet.data || dispatch.isPending}
            autoFocus
          >
            Dispatch
          </button>
          <button type="button" onClick={closeDispatchSheet}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  );
}

/** The text of the Task as the Run will be given it, which is what Dispatching approves. */
export function ApprovedText({ approved }: { approved: ApprovedTaskText | null }) {
  if (!approved) {
    return (
      <p className="muted">
        This Workflow can't be Dispatched on this Task, so there is no text to approve.
      </p>
    );
  }
  return (
    <section aria-label="Text you approve" className="run-stack">
      <h3 className="run-heading">Text you approve</h3>
      <p className="muted">
        This is the Task's text, including its Notes and any Issue Comments,
        which anyone or any Agent may have written. Dispatching approves it
        exactly as it is here. If it changes first, nothing starts, and Notes
        added later are not in the Run.
      </p>
      <pre className="run-plain" aria-label="Title">
        {approved.title}
      </pre>
      <pre className="run-plain" aria-label="Body">
        {approved.body || "(no body)"}
      </pre>
      {approved.notes?.map((note, index) => (
        <figure key={`note-${index}`} className="run-comment" aria-label="Note">
          <figcaption>
            Note by {noteByWhom(note)}
          </figcaption>
          <pre className="run-plain">{note.text}</pre>
        </figure>
      ))}
      {approved.comments?.map((comment, index) => (
        <figure key={index} className="run-comment" aria-label="Comment">
          <figcaption>{comment.author ?? "unknown author"}</figcaption>
          <pre className="run-plain">{comment.text}</pre>
        </figure>
      ))}
    </section>
  );
}
