# Only you open a Pull request, and only as a draft

Amended by [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md) (built): you can also Merge it from cdeck, and a Merge step may open and merge one without you where the Project allows that. Opening one automatically without merging it stays turned down.

Amended by [ADR-0067](0067-a-step-may-write-the-pull-requests-description.md) (built): the body is what a step of the Workflow wrote as the description, or else the summaries of the steps that changed files, in place of the latest Agent step's summary.

Amended by ADR-0036 and ADR-0037: a merged Pull request of a Task's branch moves the Task to Done, and merging the combined Pull request of a Parent Task moves its combined Child Tasks to Done, and then the Parent Task.

A Task with a Worktree branch that has commits the repository's default branch lacks can be given a Pull request, by a button on the Task and in the Run drawer. It pushes that branch unchanged to the Project's GitHub repo, never forcing, and opens a draft against the default branch, all through your `gh` login. A dialog pre-fills the title (the Task's) and the body (`Closes #N` for a Linked Task, plus the Agent step's summary where its output has one) and you may edit both before it goes. This is the one GitHub write besides an Issue step's, and it amends ADR-0010. Agent steps still get no GitHub access (ADR-0013), and Sync still moves a Card only when the Issue closes (ADR-0003), which the merge's `Closes #N` brings about.

GitHub is the source of truth: before opening, cdeck asks it whether the branch already has an open Pull request and shows that one instead of making a second. The link is kept on the Task only as a cache. The action is hidden for a Project with no GitHub repo and disabled, with the reason, while the Task has an Unfinished Run or a cancelled Agent step still stopping (ADR-0011), which may still be committing to the branch, while the branch has no new commits, or when its Worktree is gone. Uncommitted or untracked files in the Worktree only produce a warning: cdeck never commits or stashes for you. Opening one moves no Card, labels no Issue and changes nothing about Worktree cleanup.

## Considered Options

- **A Pull request Step in a Workflow file**: automatable, but a Run would then write code to GitHub with nobody having read it, against ADR-0013's rule that its code gets a stranger's-pull-request review. A Gate before it would only repeat the button.
- **Opening one automatically after `/implement`**: the same objection, with no point at which you look.
- **Ready for review rather than draft**: one step fewer, but it signals review-worthy work that nobody has reviewed.
- **Rewriting the branch name, or choosing the base**: more control, but a second set of choices; you can retarget on GitHub.
- **Trusting the stored link alone**: simpler, but a Pull request opened by hand or elsewhere would be duplicated.

## Consequences

- A push can fail where the remote branch has diverged or your `gh` login lacks rights; cdeck shows why and does nothing else.
- A merged or closed Pull request leaves the cached link stale until asked again.
- Where a Workflow's output has no summary, the body is just `Closes #N`, or empty for a Local Task.
