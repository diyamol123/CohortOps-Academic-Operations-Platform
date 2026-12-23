import { useCallback, useEffect, useState, type FormEvent } from 'react'

type Data = Record<string, unknown>
type Request = (path: string, options?: RequestInit) => Promise<Data | null>

type TeamSummary = {
  team_id: string
  name: string
  open_cases: number
  due_follow_ups: number
  overdue_follow_ups: number
  eligible_counselors: Array<{ user_id: string; subject: string }>
}

type EligibleOwner = {
  user_id: string
  subject: string
  team_id: string | null
  cohort_id: string | null
  active_case_count: number
}

type ReassignmentCandidate = {
  case_id: string
  case_revision: number
  enrollment_id: string
  cohort_id: string
  current_team_id: string | null
  current_assignee_id: string | null
  overdue_follow_ups: number
  reason: string
  suggested_owner: EligibleOwner | null
}

type TargetDraft = {
  selected: boolean
  enrollment_id: string
  case_id: string
  target_team_id: string
  target_assignee_id: string
  follow_up_days: string
  include_outreach: boolean
  recipient_destination: string
}

const show = (value: unknown) => {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

const asArray = (value: unknown): Data[] =>
  Array.isArray(value) ? value.filter((item): item is Data => Boolean(item && typeof item === 'object')) : []

export default function P4TeamCapacity({
  institution,
  program,
  cohort,
  request,
  initialFindingId = '',
  initialFindingRevision = '1',
  onInspectCase,
}: {
  institution: string
  program: string
  cohort: string
  request: Request
  initialFindingId?: string
  initialFindingRevision?: string
  onInspectCase?: (caseId: string) => void
}) {
  const [capacity, setCapacity] = useState<Data | null>(null)
  const [proposals, setProposals] = useState<Data[]>([])
  const [commands, setCommands] = useState<Data[]>([])
  const [targetDrafts, setTargetDrafts] = useState<Record<string, TargetDraft>>({})

  const [proposalKind, setProposalKind] = useState<'bulk_assignment' | 'team_escalation'>('bulk_assignment')
  const [findingId, setFindingId] = useState(initialFindingId)
  const [findingRevision, setFindingRevision] = useState(initialFindingRevision)
  const [playbookKey, setPlaybookKey] = useState('')
  const [selectedApprovalTargets, setSelectedApprovalTargets] = useState<Record<string, Record<string, boolean>>>({})
  const [reconcileInputs, setReconcileInputs] = useState<
    Record<string, { mode: string; resolution: string; note: string }>
  >({})

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (initialFindingId) setFindingId(initialFindingId)
    if (initialFindingRevision) setFindingRevision(initialFindingRevision)
  }, [initialFindingId, initialFindingRevision])

  const loadAll = useCallback(async () => {
    if (!institution || !program) return
    setLoading(true)
    setError('')
    try {
      const capParams = new URLSearchParams({ institution_id: institution, program_id: program })
      if (cohort.trim()) capParams.set('cohort_id', cohort.trim())
      const baseParams = new URLSearchParams({ institution_id: institution, program_id: program })

      const [capRes, propRes, cmdRes] = await Promise.all([
        request(`/team-capacity?${capParams}`),
        request(`/proposals?${baseParams}`),
        request(`/commands?${baseParams}`),
      ])

      setCapacity(capRes)
      const nextProps = asArray(propRes?.items)
      setProposals(nextProps)
      setCommands(asArray(cmdRes?.items))

      const candidates = Array.isArray(capRes?.reassignment_candidates)
        ? (capRes.reassignment_candidates as ReassignmentCandidate[])
        : []
      const ownerIdSet = new Set(
        (Array.isArray(capRes?.eligible_owners) ? capRes.eligible_owners : [])
          .map(o => (o && typeof (o as Data).user_id === 'string' ? String((o as Data).user_id) : '')),
      )
      const nextDrafts: Record<string, TargetDraft> = {}
      candidates.forEach((cand, idx) => {
        const currentAssignee =
          cand.current_assignee_id && ownerIdSet.has(cand.current_assignee_id)
            ? cand.current_assignee_id
            : ''
        nextDrafts[cand.case_id] = {
          selected: idx < 5,
          enrollment_id: cand.enrollment_id,
          case_id: cand.case_id,
          target_team_id: cand.suggested_owner?.team_id ?? cand.current_team_id ?? '',
          target_assignee_id: cand.suggested_owner?.user_id ?? currentAssignee,
          follow_up_days: '3',
          include_outreach: false,
          recipient_destination: '',
        }
      })
      setTargetDrafts(nextDrafts)

      const nextAppTargets: Record<string, Record<string, boolean>> = {}
      nextProps.forEach(prop => {
        const pid = String(prop.id ?? '')
        const content = (prop.content ?? {}) as Data
        const targets = asArray(content.targets)
        const map: Record<string, boolean> = {}
        targets.forEach(t => {
          const eid = typeof t.enrollment_id === 'string' ? t.enrollment_id : ''
          if (eid) map[eid] = true
        })
        if (typeof content.enrollment_id === 'string' && content.enrollment_id) {
          map[content.enrollment_id] = true
        }
        nextAppTargets[pid] = map
      })
      setSelectedApprovalTargets(nextAppTargets)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load Team Capacity data.')
    } finally {
      setLoading(false)
    }
  }, [institution, program, cohort, request])

  useEffect(() => {
    void loadAll()
  }, [loadAll])

  const teams = Array.isArray(capacity?.teams) ? (capacity.teams as TeamSummary[]) : []
  const owners = Array.isArray(capacity?.eligible_owners) ? (capacity.eligible_owners as EligibleOwner[]) : []
  const candidates = Array.isArray(capacity?.reassignment_candidates)
    ? (capacity.reassignment_candidates as ReassignmentCandidate[])
    : []

  async function createProposal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const chosen = Object.values(targetDrafts).filter(item => item.selected)
    if (!chosen.length) {
      setError('Select at least one reassignment or escalation candidate.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const payload: Data = {
        institution_id: institution,
        program_id: program,
        kind: proposalKind,
        targets: chosen.map(item => ({
          enrollment_id: item.enrollment_id,
          case_id: item.case_id,
          ...(item.target_team_id.trim() ? { target_team_id: item.target_team_id.trim() } : {}),
          ...(item.target_assignee_id.trim() ? { target_assignee_id: item.target_assignee_id.trim() } : {}),
          ...(item.follow_up_days.trim() ? { follow_up_days: Number(item.follow_up_days) } : {}),
          include_outreach: item.include_outreach,
          ...(item.recipient_destination.trim() ? { recipient_destination: item.recipient_destination.trim() } : {}),
        })),
      }
      if (findingId.trim()) {
        payload.finding_id = findingId.trim()
        payload.finding_revision = Number(findingRevision || '1')
      }
      if (playbookKey.trim()) {
        payload.playbook_key = playbookKey.trim()
      }
      await request('/proposals/capacity-actions', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      setNotice('Reviewable capacity proposal draft created. Case ownership remains unchanged until approval.')
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to create capacity proposal.')
    } finally {
      setLoading(false)
    }
  }

  async function approveProposal(proposal: Data) {
    const pid = String(proposal.id ?? '')
    const map = selectedApprovalTargets[pid] ?? {}
    const selectedIds = Object.entries(map)
      .filter(([, checked]) => checked)
      .map(([eid]) => eid)
    if (!selectedIds.length) {
      setError('Select at least one target to approve.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/proposals/${encodeURIComponent(pid)}/approve`, {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution,
          program_id: program,
          expected_revision: Number(proposal.revision ?? 1),
          selected_target_ids: selectedIds,
        }),
      })
      setNotice(`Proposal ${pid} approved and bound to durable ActionCommand.`)
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Proposal approval failed.')
    } finally {
      setLoading(false)
    }
  }

  async function dispatchCommand(commandId: string) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/commands/${encodeURIComponent(commandId)}/dispatch`, {
        method: 'POST',
        body: JSON.stringify({ institution_id: institution, limit: 50 }),
      })
      setNotice(`Dispatch executed for command ${commandId}. Review per-target statuses below.`)
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Command dispatch failed.')
    } finally {
      setLoading(false)
    }
  }

  async function reconcileTarget(commandId: string, targetId: string) {
    const form = reconcileInputs[targetId] ?? {
      mode: 'operator_decision',
      resolution: 'confirmed',
      note: '',
    }
    if (!form.note.trim()) {
      setError('Enter a reconciliation audit note.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(
        `/commands/${encodeURIComponent(commandId)}/targets/${encodeURIComponent(targetId)}/reconcile`,
        {
          method: 'POST',
          headers: { 'Idempotency-Key': crypto.randomUUID() },
          body: JSON.stringify({
            institution_id: institution,
            mode: form.mode,
            ...(form.mode === 'operator_decision' ? { resolution: form.resolution } : {}),
            note: form.note.trim(),
          }),
        },
      )
      setNotice(`Target ${targetId} reconciled cleanly.`)
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Reconciliation failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="p2-monitoring">
      <section className="p1-panel">
        <div className="p1-heading">
          <div>
            <span className="p1-kicker">P4 CAPACITY &amp; ESCALATION</span>
            <h2>Team Capacity, Reviewable Proposals &amp; Controlled Dispatch</h2>
          </div>
          <button className="p1-secondary" type="button" disabled={loading || !institution || !program} onClick={() => void loadAll()}>
            Refresh capacity
          </button>
        </div>

        {error && <div className="p1-error" role="alert">{error}</div>}
        {notice && <div className="p1-notice" role="status">{notice}</div>}

        {capacity && (
          <div className="p1-metrics">
            <div className="p1-metric">
              <span>Open cases</span>
              <strong>{show(capacity.open_cases_total)}</strong>
            </div>
            <div className="p1-metric">
              <span>Overdue follow-ups</span>
              <strong>{show(capacity.overdue_follow_ups_total)}</strong>
            </div>
            <div className="p1-metric">
              <span>Unknown deliveries</span>
              <strong>{show(capacity.unknown_delivery_exceptions)}</strong>
            </div>
            <div className="p1-metric">
              <span>Outreach channel</span>
              <strong>{capacity.outreach_configured === true ? 'Published' : 'Unconfigured'}</strong>
            </div>
            <div className="p1-metric">
              <span>Ownership guard</span>
              <strong>{capacity.ownership_preserved_until_approval === true ? 'Preserved' : 'Check'}</strong>
            </div>
          </div>
        )}

        <div className="p1-two">
          <div>
            <h3>Active teams</h3>
            <div className="p1-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Team</th>
                    <th>Open cases</th>
                    <th>Due follow-ups</th>
                    <th>Overdue</th>
                    <th>Counselors</th>
                  </tr>
                </thead>
                <tbody>
                  {teams.length ? teams.map(team => (
                    <tr key={team.team_id}>
                      <td>{team.name} ({team.team_id})</td>
                      <td>{team.open_cases}</td>
                      <td>{team.due_follow_ups}</td>
                      <td>{team.overdue_follow_ups}</td>
                      <td>{team.eligible_counselors.length}</td>
                    </tr>
                  )) : <tr><td colSpan={5}>No active teams in scope.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h3>Eligible counselor owners</h3>
            <div className="p1-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Subject / ID</th>
                    <th>Team</th>
                    <th>Active cases</th>
                  </tr>
                </thead>
                <tbody>
                  {owners.length ? owners.map(owner => (
                    <tr key={`${owner.user_id}-${owner.team_id ?? 'all'}`}>
                      <td>{owner.subject} ({owner.user_id.slice(0, 8)}…)</td>
                      <td>{owner.team_id ?? 'All program teams'}</td>
                      <td>{owner.active_case_count}</td>
                    </tr>
                  )) : <tr><td colSpan={3}>No eligible counselors found.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">REVIEWABLE CAPACITY PROPOSAL</span>
        <h2>Reassignment &amp; Escalation Candidates</h2>
        <p className="p1-muted">
          Select candidates below to draft a reviewable capacity proposal. Creating a draft does not mutate case ownership or dispatch outreach.
        </p>

        <form className="p1-form" onSubmit={e => void createProposal(e)}>
          <div className="p1-fields">
            <label>
              Proposal kind
              <select value={proposalKind} onChange={e => setProposalKind(e.target.value as 'bulk_assignment' | 'team_escalation')}>
                <option value="bulk_assignment">bulk_assignment</option>
                <option value="team_escalation">team_escalation</option>
              </select>
            </label>
            <label>
              Optional Finding UUID
              <input value={findingId} onChange={e => setFindingId(e.target.value)} placeholder="Finding UUID (optional)" />
            </label>
            <label>
              Finding revision
              <input type="number" min="1" value={findingRevision} onChange={e => setFindingRevision(e.target.value)} />
            </label>
            <label className="wide">
              Optional Outreach Playbook key (leave empty for assignment/escalation only)
              <input value={playbookKey} onChange={e => setPlaybookKey(e.target.value)} placeholder="e.g. missed_milestone_check_in" />
            </label>
          </div>

          <div className="p1-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Include</th>
                  <th>Case / Reason</th>
                  <th>Target team</th>
                  <th>Target counselor</th>
                  <th>Follow-up (days)</th>
                  <th>Outreach?</th>
                  <th>Synthetic destination</th>
                </tr>
              </thead>
              <tbody>
                {candidates.length ? candidates.map(cand => {
                  const draft = targetDrafts[cand.case_id]
                  if (!draft) return null
                  const update = (patch: Partial<TargetDraft>) =>
                    setTargetDrafts(prev => ({ ...prev, [cand.case_id]: { ...prev[cand.case_id], ...patch } }))
                  return (
                    <tr key={cand.case_id}>
                      <td>
                        <input
                          type="checkbox"
                          checked={draft.selected}
                          onChange={e => update({ selected: e.target.checked })}
                        />
                      </td>
                      <td>
                        <strong>{cand.case_id.slice(0, 8)}…</strong> rev {cand.case_revision}
                        <br />
                        <span className="p1-muted">{cand.reason} · overdue={cand.overdue_follow_ups}</span>
                      </td>
                      <td>
                        <select value={draft.target_team_id} onChange={e => update({ target_team_id: e.target.value })}>
                          <option value="">Keep team</option>
                          {teams.map(t => (
                            <option key={t.team_id} value={t.team_id}>{t.team_id}</option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <select value={draft.target_assignee_id} onChange={e => update({ target_assignee_id: e.target.value })}>
                          <option value="">Keep / unassigned</option>
                          {owners.map(o => (
                            <option key={o.user_id} value={o.user_id}>
                              {o.subject} ({o.team_id ?? 'any'})
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <input
                          type="number"
                          min="1"
                          max="90"
                          value={draft.follow_up_days}
                          onChange={e => update({ follow_up_days: e.target.value })}
                        />
                      </td>
                      <td>
                        <input
                          type="checkbox"
                          checked={draft.include_outreach}
                          onChange={e => update({ include_outreach: e.target.checked })}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          value={draft.recipient_destination}
                          onChange={e => update({ recipient_destination: e.target.value })}
                          placeholder="learner@cohortops.example"
                        />
                      </td>
                    </tr>
                  )
                }) : <tr><td colSpan={7}>No reassignment or escalation candidates right now.</td></tr>}
              </tbody>
            </table>
          </div>

          <div className="p1-actions">
            <button className="p1-primary" disabled={loading || !candidates.length}>
              Create reviewable proposal
            </button>
          </div>
        </form>
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">EXPLICIT HUMAN APPROVAL</span>
        <h2>Proposals Queue</h2>
        <div className="p3-grid">
          {proposals.length ? proposals.map(prop => {
            const pid = String(prop.id ?? '')
            const content = (prop.content ?? {}) as Data
            const targets = asArray(content.targets)
            const singleEnr = typeof content.enrollment_id === 'string' ? content.enrollment_id : ''
            const targetList = targets.length
              ? targets
              : (singleEnr ? [{ enrollment_id: singleEnr, case_id: content.case_id, playbook_key: content.playbook_key }] : [])
            return (
              <article className="p3-card" key={pid}>
                <div className="p1-heading">
                  <div>
                    <span className="p1-kicker">{show(prop.kind)} · REV {show(prop.revision)}</span>
                    <h4>Proposal {pid}</h4>
                  </div>
                  <span className={`p3-badge ${prop.status === 'approved' ? 'ok' : 'warn'}`}>
                    {show(prop.status)}
                  </span>
                </div>
                <p className="p1-muted">
                  Outreach playbook: {show(content.playbook_key)} · Outreach config rev: {show(content.outreach_config_revision)} · Expires: {show(prop.expires_at)}
                </p>
                {targetList.length > 0 && prop.status === 'draft' && (
                  <ul className="p3-list">
                    {targetList.map((t, idx) => {
                      const eid = String(t.enrollment_id ?? '')
                      const checked = Boolean(selectedApprovalTargets[pid]?.[eid])
                      return (
                        <li key={`${eid}-${idx}`}>
                          <label>
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={e =>
                                setSelectedApprovalTargets(prev => ({
                                  ...prev,
                                  [pid]: { ...(prev[pid] ?? {}), [eid]: e.target.checked },
                                }))
                              }
                            />{' '}
                            Enrollment {eid} · Case {show(t.case_id)} · Team {show(t.target_team_id)} · Outreach {show(t.include_outreach)}
                          </label>
                        </li>
                      )
                    })}
                  </ul>
                )}
                {prop.status === 'draft' && (
                  <div className="p1-actions">
                    <button className="p1-primary" type="button" disabled={loading} onClick={() => void approveProposal(prop)}>
                      Approve selected targets
                    </button>
                  </div>
                )}
              </article>
            )
          }) : <p className="p1-muted">No capacity or intervention proposals created in this scope yet.</p>}
        </div>
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">EXECUTION LEDGER &amp; RECONCILIATION</span>
        <h2>Approved Action Commands &amp; Per-Target Audit</h2>
        <div className="p3-grid">
          {commands.length ? commands.map(cmd => {
            const cmdId = String(cmd.id ?? '')
            const targets = asArray(cmd.targets)
            const hasPending = targets.some(t => t.execution_status === 'pending')
            return (
              <article className="p3-card" key={cmdId}>
                <div className="p1-heading">
                  <div>
                    <span className="p1-kicker">{show(cmd.command_type)} · APPROVAL {show(cmd.approval_id)}</span>
                    <h4>Command {cmdId}</h4>
                  </div>
                  <span className={`p3-badge ${cmd.status === 'completed' ? 'ok' : 'warn'}`}>
                    {show(cmd.status)}
                  </span>
                </div>
                <p>
                  <strong>Status counts:</strong> {show(cmd.status_counts)} ·{' '}
                  <strong>Outreach config rev:</strong> {show(cmd.outreach_config_revision)}
                </p>
                {hasPending && (
                  <div className="p1-actions">
                    <button className="p1-primary" type="button" disabled={loading} onClick={() => void dispatchCommand(cmdId)}>
                      Dispatch pending targets
                    </button>
                  </div>
                )}

                <div className="p1-table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Enrollment / Case</th>
                        <th>Execution status</th>
                        <th>Target team / owner</th>
                        <th>Playbook</th>
                        <th>Provider corr ID</th>
                        <th>Failure / Detail</th>
                        <th>Attempts / Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {targets.map(t => {
                        const tid = String(t.id ?? '')
                        const caseRef = typeof t.case_id === 'string' ? t.case_id : ''
                        const rec = reconcileInputs[tid] ?? {
                          mode: 'operator_decision',
                          resolution: 'confirmed',
                          note: '',
                        }
                        const updateRec = (patch: Partial<typeof rec>) =>
                          setReconcileInputs(prev => ({ ...prev, [tid]: { ...rec, ...patch } }))
                        return (
                          <tr key={tid}>
                            <td>
                              {show(t.enrollment_id)}
                              <br />
                              {caseRef && onInspectCase ? (
                                <button className="p1-secondary" type="button" onClick={() => onInspectCase(caseRef)}>
                                  Case {caseRef.slice(0, 8)}…
                                </button>
                              ) : (
                                show(t.case_id)
                              )}
                            </td>
                            <td>
                              <span className={`p3-badge ${t.execution_status === 'confirmed' ? 'ok' : 'warn'}`}>
                                {show(t.execution_status)}
                              </span>
                            </td>
                            <td>
                              {show(t.target_team_id)} / {show(t.target_assignee_id)}
                            </td>
                            <td>{show(t.playbook_key)}</td>
                            <td>{show(t.provider_correlation_id)}</td>
                            <td>{show(t.failure_code ?? t.reconciliation_note)}</td>
                            <td>
                              <span className="p1-muted">attempts={show(t.attempt_count)}</span>
                              {t.execution_status === 'unknown_delivery' && (
                                <div className="p1-form">
                                  <select value={rec.mode} onChange={e => updateRec({ mode: e.target.value })}>
                                    <option value="operator_decision">operator_decision</option>
                                    <option value="query_provider">query_provider</option>
                                  </select>
                                  {rec.mode === 'operator_decision' && (
                                    <select value={rec.resolution} onChange={e => updateRec({ resolution: e.target.value })}>
                                      <option value="confirmed">confirmed</option>
                                      <option value="failed">failed</option>
                                      <option value="cancelled">cancelled</option>
                                    </select>
                                  )}
                                  <input
                                    type="text"
                                    value={rec.note}
                                    placeholder="Reconciliation audit note"
                                    onChange={e => updateRec({ note: e.target.value })}
                                  />
                                  <button
                                    className="p1-secondary"
                                    type="button"
                                    disabled={loading}
                                    onClick={() => void reconcileTarget(cmdId, tid)}
                                  >
                                    Reconcile
                                  </button>
                                </div>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </article>
            )
          }) : <p className="p1-muted">No bound action commands executed in this scope yet.</p>}
        </div>
      </section>
    </div>
  )
}
