# An Agent may resolve a Combine step's Conflicts, and a Gate always follows

Amended by [ADR-0049](0049-an-agent-may-resolve-a-child-runs-blockers-conflict-and-no-gate-follows.md) (built): a Child Run's `blockers_conflict` may be resolved by an Agent too, in a step with no Gate; the paragraph "Only a Combine step" and the rejected "Covering `blockers_conflict` too" no longer hold.

Status: accepted. Amends ADR-0029 and ADR-0037.

A Conflict at the end of a Parent Run fails the Run until you resolve it by hand in a Session and Retry. ADR-0029 turned down an Agent doing it and left the question for a later decision, which this is. ADR-0037 turned one down too, for Conflicts between blockers. The reasons were that it would write resolutions nobody asked for, with nobody looking. ADR-0013's branch check is no obstacle, because the merge moves only the Parent Task's own branch.

**You opt in beforehand.** The opt-in is a `resolve:` block on the Combine step in a Workflow file, or a checkbox when you confirm Run children. Without it nothing changes: the step fails with `combine_conflict`, as ADR-0029 has it.

**cdeck merges and commits, and the Agent only edits files.** When a merge meets a Conflict, cdeck leaves it open in the Parent Task's Worktree and an Agent edits the files. cdeck checks the result, makes the merge commit and goes on to the next merge. Each merge that meets a Conflict gets an Attempt of its own.

**A Gate always follows.** Once all merges are done, a step that has a Resolution holds the Run At a Gate, before any later Step. No file can leave that Gate out. `go` keeps the Resolution and the Run carries on. `no` puts the branch back and fails the step. A step that met no Conflict has no such Gate.

The opt-in answers "nobody asked for", and the Gate answers "nobody looking". Unless the Agent asks, you are needed once, with a proposal to review instead of a failure to repair.

**Only a Combine step.** It merges onto a branch that belongs to the Parent Task itself, after the Child Runs it combines have ended, so one Gate right after it comes before anything builds on the Resolution. A Child Run that starts from several blockers (ADR-0037) has no such place. Its `blockers_conflict` stays yours to resolve, and covering it is a separate decision. Other Steps merge no branches.

## Putting the branch back

| What happens | The branch goes back to |
| --- | --- |
| The Agent asks | just before the merge that asked |
| The Agent can't resolve the Conflict, or its Attempt fails for any reason | before the step |
| You carry on without answering, answer `no` or Cancel | before the step |

cdeck puts the branch back only if the branch and the files are exactly as cdeck left them, or as its running Attempt made them. Otherwise it leaves them alone and names the commit the branch began at. Nothing is ever put back past a commit of yours.

ADR-0035 fails another Task's Attempt when a branch is rewritten meanwhile, and putting this one back is a rewrite. The branch check of other Tasks' Attempts therefore ignores cdeck's own moves of this branch, a put-back included.

## Asking, Accept and protected files

- **Asking.** The Agent may ask you when the two sides contradict each other. Your Answer starts a new Attempt on the same Conflict. Carrying on without answering fails the step, where it lets an Agent step succeed (ADR-0021): there is no output to go on with while the Conflict is unresolved.
- **Accept.** It applies where an Attempt failed only because other branches or tags changed. For an Agent step, Accept only carries on (ADR-0013). Here the branch was put back by then, so Accept also rebuilds the step's Resolutions. It is refused if the branch has moved since.
- **Files the Agent may not write.** These are `.claude/`, `.codex/`, `.agents/` and `.mcp.json`, at the top or deeper (ADR-0013). A Conflict in one starts no Agent, and only you can resolve it, in a Session.

## Considered Options

- **Leaving Conflicts to you**: nothing to build, but a Run that did all its work unattended still ends as a failure you have to repair.
- **A Session with a pre-filled prompt**: you would attend it, but the Run has still failed, and you have to open the Session, see it through and Retry.
- **An Agent begun by a button after the failure**: no opt-in needed, but it needs you twice, once to press it and once to review.
- **One switch per Project**: set once, but a Workflow file would no longer show what its Run may do.
- **The Agent running the merges and commits itself**: less for cdeck to do, but the sandbox can't write `.claude/`, which a merge may have to, and the Agent could rewrite history.
- **The Gate after the review step**: one stop for both, but the review would build on a Resolution nobody had seen.
- **Covering `blockers_conflict` too**: fewer stops still, but later children would build on the Resolution, so a Gate would hold up the middle of the graph.

## Consequences

- With the opt-in, a Combine step is no longer carried out by cdeck alone. Its Attempts have their own record, cost and limits, as an Agent step's do.
- A Conflict is open in the Worktree only while an Attempt works on it. While the Run is Asking or has failed, the branch holds no half-finished merge, unless cdeck had to leave it alone.
- The Gate is the step's own, so it differs from ADR-0016: its choices are `go` and `no`, not a list from the file, and `no` fails the step instead of leaving the outcome to a Condition.
- `go` or `no` settles all the step's Resolutions together. You can't keep one and refuse another.
- If you commit on the Parent Task's branch while the Run is At that Gate, `no` still fails the step, but the branch stays as it is and is yours to sort out.
- `go` is no substitute for reading the code. The combined branch still deserves the review a stranger's Pull request would get (ADR-0013).
- A Resolution can pass cdeck's check and still be wrong, which is why the Gate can't be left out.
