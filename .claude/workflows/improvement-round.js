export const meta = {
  name: 'improvement-round',
  description: 'One round of the improvement loop: find defects in each area, reproduce and fix them on a branch, review each commit',
  whenToUse: 'docs/improvement-loop.md says when. args is what tools/improvement_loop.py plan prints, with an optional "notes" text about this computer.',
  phases: [{ title: 'Find' }, { title: 'Fix' }, { title: 'Review' }, { title: 'Repair' }],
}

const FINDINGS = {
  type: 'object', required: ['read', 'findings'],
  properties: {
    read: { type: 'array', items: { type: 'string' }, description: 'paths of the files that you read completely, written as in the plan' },
    findings: { type: 'array', items: {
      type: 'object', required: ['title', 'file', 'line', 'evidence', 'fix'],
      properties: { title: { type: 'string' }, file: { type: 'string' }, line: { type: 'integer' }, evidence: { type: 'string', description: 'the command that you ran, its result, and the right result' }, fix: { type: 'string' } },
    } },
  },
}
const FIXES = {
  type: 'object', required: ['results'],
  properties: { results: { type: 'array', items: {
    type: 'object', required: ['title', 'file', 'severity', 'reach', 'outcome', 'reason'],
    properties: { title: { type: 'string' }, file: { type: 'string' }, severity: { enum: ['major', 'minor'] }, reach: { enum: ['ordinary', 'rare'], description: 'ordinary: a user who follows the documentation meets it. rare: it takes a fault of the computer, bad timing or unusual input' }, outcome: { enum: ['fixed', 'dropped', 'rejected', 'deferred'] }, reason: { type: 'string' }, commit: { type: 'string', description: 'full hash, when fixed' } },
  } } },
}
const REVIEW = {
  type: 'object', required: ['verdicts'],
  properties: { verdicts: { type: 'array', items: {
    type: 'object', required: ['commit', 'keep', 'reason'],
    properties: { commit: { type: 'string' }, keep: { type: 'boolean' }, reason: { type: 'string' } },
  } } },
}

const REPAIRS = {
  type: 'object', required: ['repairs'],
  properties: { repairs: { type: 'array', items: {
    type: 'object', required: ['commit', 'reason'],
    properties: { commit: { type: 'string', description: 'the reviewed commit' }, repair: { type: 'string', description: 'full hash of the new commit, when it worked' }, reason: { type: 'string' } },
  } } },
}

const COMMON = `${args.notes ? args.notes + '\n' : ''}Follow docs/improvement-loop.md: "What counts" says which findings are worth a change, and "Limits" says what nobody may do in a round. This is round ${args.round}, on commit ${args.commit}.`

const find = name => agent(`${COMMON}

Find defects in the area "${name}". The plan ${args.plan} lists its files under areas["${name}"].files, with the lines that no test runs. Read only that part of the plan. Change nothing in the repository. Put scripts and output in a new temporary folder.
Look first for ${args.focus}. Then look for the other two kinds in "What counts".
Read the files with read_before false completely, because nobody has read them in this loop. Start with those that users depend on most. List in "read" only the files that you read from the first line to the last. Read their tests and callers as far as you need them.
Report a finding only after you ran something that shows it. An empty list is a good result: do not fill it.
areas["${name}"].known lists earlier findings. Do not report them again, unless you have new proof against the reason of a rejected one. The fixer gets the dropped ones without you.`, { label: `find:${name}`, phase: 'Find', schema: FINDINGS })

const fix = (found, name) => agent(`${COMMON}

You are in your own worktree. Start with: git switch -c loop/${args.round}-${name} ${args.commit}
First try the dropped fixes again: areas["${name}"].known in ${args.plan} lists them with the outcome "dropped". The defect is real, but a reviewer showed that the fix in "commit" breaks something, and "reason" says what. Cherry-pick it without a commit, with its "repair" when it has one, repair exactly that, check it with the reviewer's own example, and commit. When you cannot repair it without a new break, the outcome is "dropped".
Then take the findings below. Another agent reported them for the area "${name}". Do not trust them. For each one:
1. Reproduce it yourself. When it does not reproduce, or does not match "What counts", the outcome is "rejected".
2. When the fix needs a decision under "Limits", the outcome is "deferred". Say which decision.
3. Otherwise write the smallest test that fails because of the defect, in the test file that covers this code. See it fail. A simplification needs no new test, but the tests that cover the code must exist and pass.
4. Fix the cause with the least code, at every place that has the same defect. Run the tests of each file that you changed and of its callers.
5. Make one commit for each finding. It must work without the others. When it needs one of them, start "reason" with: needs, and the hash. Add files by name. Do not commit generated files, versions, CHANGELOG.md or tools/coverage-baseline.json. The round does that once for all areas.
Set the severity as "What counts" defines it, not as the other agent did. Keep the title of each finding. Before you finish, git status must be clean.

Findings:
${JSON.stringify(found?.findings ?? [])}`, { label: `fix:${name}`, phase: 'Fix', schema: FIXES, isolation: 'worktree' }).then(done => ({ found, results: done?.results ?? null }))

const review = async ({ found, results }, name) => {
  if (!found) return { name, failed: 'find' }
  if (!results) return { name, failed: 'fix' }
  const commits = results.filter(row => row.outcome === 'fixed').map(row => row.commit)
  const reply = commits.length && await agent(`${COMMON}

Review these commits of the area "${name}", each with git show: ${commits.join(' ')}
You did not write them. Try to prove that each one breaks something: a caller that relied on the old behavior, data on disk from an earlier version, the other host, a message or document that is wrong now, a test that passes without the fix. Run code for it. To run a commit, make a worktree of it in a new temporary folder, and remove it afterwards.
Set keep to false only for a break that you showed, or when the test does not fail without the fix, or when the change is larger than its use. Give the proof in "reason", and the smallest repair if there is one. Answer for every commit.`, { label: `review:${name}`, phase: 'Review', schema: REVIEW })
  const verdict = row => (reply?.verdicts ?? []).find(item => row.commit.startsWith(item.commit) || item.commit.startsWith(row.commit))
  return { name, read: found.read, findings: results.map(row => {
    if (row.outcome !== 'fixed') return row
    const answer = verdict(row)
    return answer?.keep ? row : { ...row, outcome: 'dropped', reason: answer ? answer.reason : 'no review' }
  }) }
}

// Most dropped fixes need only a few lines, and the reviewer has just named them. One try, then a new reviewer.
const repair = async (result, name) => {
  const dropped = (result.findings ?? []).filter(row => row.outcome === 'dropped' && row.commit)
  if (!dropped.length) return result
  const same = (a, b) => a.startsWith(b) || b.startsWith(a)
  const reply = await agent(`${COMMON}

You are in your own worktree. Start with: git switch -c loop/${args.round}-${name}-repair loop/${args.round}-${name}
A reviewer showed that each commit below breaks something. Its fix is right in principle. For each one, add one commit that repairs exactly what the reviewer showed, with the reviewer's example as a test. Start from the repair that the reviewer names, but check it: look for the next case that it gets wrong. Run the tests of the files that you changed. Leave out "repair" when no small change makes it right, and say why. Do not commit generated files. Before you finish, git status must be clean.

${JSON.stringify(dropped.map(({ title, commit, reason }) => ({ title, commit, reason })))}`, { label: `repair:${name}`, phase: 'Repair', schema: REPAIRS, isolation: 'worktree' })
  const repairs = (reply?.repairs ?? []).filter(row => row.repair)
  const second = repairs.length && await agent(`${COMMON}

A first reviewer showed a break in each "commit" of the area "${name}", and "repair" is a later commit that removes it. Review each pair as one change, with git show. Repeat the first reviewer's example, and try to prove that the pair still breaks something that worked on ${args.commit}. Make a worktree of the repair in a new temporary folder to run code, and remove it afterwards. Set keep to false only for a break that you showed. Answer for every pair, with the hash of "repair" as "commit".

${JSON.stringify(repairs.map(row => ({ ...row, first_review: dropped.find(item => same(item.commit, row.commit))?.reason })))}`, { label: `review again:${name}`, phase: 'Repair', schema: REVIEW })
  return { ...result, findings: result.findings.map(row => {
    const mine = row.outcome === 'dropped' && row.commit && repairs.find(item => same(item.commit, row.commit))
    const verdict = mine && (second?.verdicts ?? []).find(item => same(item.commit, mine.repair))
    if (!verdict) return row
    return verdict.keep ? { ...row, outcome: 'fixed', repair: mine.repair, reason: mine.reason } : { ...row, repair: mine.repair, reason: verdict.reason }
  }) }
}

const done = (await pipeline(args.areas, find, fix, review, repair)).map((result, index) => result ?? { name: args.areas[index], failed: 'error' })
const failed = done.filter(result => result.failed)
if (failed.length) log(`No result, so these stay open: ${failed.map(result => `${result.name} (${result.failed})`).join(', ')}`)
return {
  commit: args.commit,
  failed: failed.map(result => result.name),
  areas: Object.fromEntries(done.filter(result => !result.failed).map(({ name, read, findings }) => [name, { read, findings }])),
}
