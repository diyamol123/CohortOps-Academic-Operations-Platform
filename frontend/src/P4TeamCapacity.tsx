import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { formatDateTime, humanizeCode, shortHandle } from './ui/enterpriseModel'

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

type FindingOption = {
  finding_id: string
  revision: number
  title: string
  cohort_name?: string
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

const PLAYBOOK_OPTIONS = [
  { key: '', label: 'None — Assignment or escalation only' },
  { key: 'missed_milestone_check_in', label: 'Missed Milestone Check-In' },
  { key: 'counselor_assignment_check_in', label: 'Counselor Assignment Check-In' },
]

function playbookLabel(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return 'Assignment / Escalation only'
  const match = PLAYBOOK_OPTIONS.find(p => p.key === value)
  return match ? match.label : humanizeCode(value)
}

function proposalKindLabel(value: unknown): string {
  if (value === 'bulk_assignment') return 'Bulk Caseload Reassignment'
  if (value === 'team_escalation') return 'Team Escalation'
  if (value === 'intervention_plan') return 'Intervention Outreach Plan'
  return humanizeCode(value)
}

function executionStatusBadge(status: unknown): { label: string; cls: string } {
  const s = String(status ?? '')
  if (s === 'confirmed') return { label: 'Confirmed', cls: 'co-pill-ok' }
  if (s === 'completed') return { label: 'Completed', cls: 'co-pill-ok' }
  if (s === 'pending') return { label: 'Ready to Dispatch', cls: 'co-pill-info' }
  if (s === 'unknown_delivery') return { label: 'Pending Delivery Confirmation', cls: 'co-pill-warn' }
  if (s === 'failed' || s === 'blocked' || s === 'cancelled') return { label: humanizeCode(s), cls: 'co-pill-danger' }
  return { label: humanizeCode(s || 'pending'), cls: 'co-pill-neutral' }
}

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
  const [findingOptions, setFindingOptions] = useState<FindingOption[]>([])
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

      const [capRes, propRes, cmdRes, findRes] = await Promise.allSettled([
        request(`/team-capacity?${capParams}`),
        request(`/proposals?${baseParams}`),
        request(`/commands?${baseParams}`),
        request(`/operations/findings?${capParams}`),
      ])

      if (capRes.status === 'rejected') throw capRes.reason
      if (propRes.status === 'rejected') throw propRes.reason
      if (cmdRes.status === 'rejected') throw cmdRes.reason

      const capVal = capRes.value
      const propVal = propRes.value
      const cmdVal = cmdRes.value

      setCapacity(capVal)
      const nextProps = Array.isArray(propVal?.items)
        ? (propVal.items as Data[])
        : []
      setProposals(nextProps)
      setCommands(Array.isArray(cmdVal?.items) ? (cmdVal.items as Data[]) : [])

      if (findRes.status === 'fulfilled' && Array.isArray(findRes.value?.items)) {
        const mappedFindings: FindingOption[] = (findRes.value.items as Data[])
          .filter(item => typeof item.finding_id === 'string')
          .map(item => ({
            finding_id: String(item.finding_id),
            revision: typeof item.revision === 'number' ? item.revision : 1,
            title:
              typeof item.concern === 'string' && item.concern.trim()
                ? item.concern
                : typeof item.title === 'string' && item.title.trim()
                  ? item.title
                  : typeof item.cohort_name === 'string'
                    ? item.cohort_name
                    : 'Cohort Alert',
            cohort_name: typeof item.cohort_name === 'string' ? item.cohort_name : undefined,
          }))
        setFindingOptions(mappedFindings)
      } else {
        setFindingOptions([])
      }

      const candidates = Array.isArray(capVal?.reassignment_candidates)
        ? (capVal.reassignment_candidates as ReassignmentCandidate[])
        : []
      const ownerIdSet = new Set(
        (Array.isArray(capVal?.eligible_owners) ? capVal.eligible_owners : [])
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
        const targets = Array.isArray(content.targets) ? (content.targets as Data[]) : []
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
      setError(e instanceof Error ? e.message : 'Unable to load Team Workload data.')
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

  const teamNameById = new Map<string, string>(teams.map(t => [t.team_id, t.name || t.team_id]))
  const ownerNameById = new Map<string, string>(owners.map(o => [o.user_id, o.subject || shortHandle(o.user_id, 'USR')]))
  const maxTeamOpen = Math.max(1, ...teams.map(t => t.open_cases || 0))
  const maxOwnerCases = Math.max(1, ...owners.map(o => o.active_case_count || 0))

  const selectedCandidatesCount = Object.values(targetDrafts).filter(item => item.selected).length

  async function createProposal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const chosen = Object.values(targetDrafts).filter(item => item.selected)
    if (!chosen.length) {
      setError('Select at least one support case candidate before creating a proposal.')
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
      setNotice('Rebalancing proposal drafted. Case ownership stays unchanged until explicitly approved below.')
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to create workload proposal.')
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
      setError('Select at least one learner target to approve.')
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
      setNotice(`Proposal ${shortHandle(pid, 'PROP')} approved and bound to an action command.`)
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
      setNotice(`Action command ${shortHandle(commandId, 'CMD')} dispatched. Review delivery confirmation below.`)
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Action dispatch failed.')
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
      setError('Enter an audit note explaining how delivery status was confirmed.')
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
      setNotice('Delivery confirmation recorded in audit ledger.')
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Delivery confirmation failed.')
    } finally {
      setLoading(false)
    }
  }

  const openCasesTotal = Number(capacity?.open_cases_total ?? 0)
  const overdueTotal = Number(capacity?.overdue_follow_ups_total ?? 0)
  const pendingConfirmTotal = Number(capacity?.unknown_delivery_exceptions ?? 0)
  const outreachReady = capacity?.outreach_configured === true
  const ownershipGuarded = capacity?.ownership_preserved_until_approval === true

  const linkedFindingMatch = findingId
    ? findingOptions.find(f => f.finding_id === findingId)
    : undefined

  return (
    <div className="co-stack">
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">MANAGER WORKLOAD &amp; APPROVALS</span>
          <h1 className="co-page-title">Team Workload &amp; Approvals</h1>
          <p className="co-page-subtitle">
            Monitor team caseloads, draft reassignment or escalation proposals, approve bounded outreach, and confirm pending deliveries.
          </p>
        </div>
        <button
          className="co-btn-secondary"
          type="button"
          disabled={loading || !institution || !program}
          onClick={() => void loadAll()}
        >
          Refresh Workload
        </button>
      </div>

      {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
      {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

      {!program ? (
        <div className="co-banner co-banner-info">
          <span>Select a specific Programme in the scope bar above to load team caseloads and approval queues.</span>
        </div>
      ) : null}

      {/* Top 4-Card KPI Strip */}
      <div className="co-kpi-grid">
        <div className="co-kpi-card">
          <span className="co-kpi-label">Open Support Cases</span>
          <strong className="co-kpi-value">{capacity ? openCasesTotal : '—'}</strong>
          <span className="co-kpi-foot">Active cases in selected programme</span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Overdue Follow-Ups</span>
          <strong className="co-kpi-value" style={overdueTotal > 0 ? { color: 'var(--co-danger-ink)' } : undefined}>
            {capacity ? overdueTotal : '—'}
          </strong>
          <span className="co-kpi-foot">
            {overdueTotal > 0 ? 'Requires manager triage or rebalancing' : 'All scheduled follow-ups on track'}
          </span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Pending Delivery Confirmation</span>
          <strong className="co-kpi-value" style={pendingConfirmTotal > 0 ? { color: 'var(--co-warn-ink)' } : undefined}>
            {capacity ? pendingConfirmTotal : '—'}
          </strong>
          <span className="co-kpi-foot">
            {pendingConfirmTotal > 0 ? 'Ambiguous provider responses awaiting check' : 'No unconfirmed deliveries'}
          </span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Approved Outreach Policy</span>
          <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
            {capacity ? (outreachReady ? 'Published & Active' : 'Not Configured') : '—'}
          </strong>
          <span className="co-kpi-foot">
            {ownershipGuarded ? 'Ownership preserved until approved' : 'Verify approval guardrail'}
          </span>
        </div>
      </div>

      {/* Team Load & Counsellor Ownership 2-Column Visual Summary */}
      <div className="co-sub-two">
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">TEAM CASELOAD BALANCE</span>
              <h2>Support Teams ({teams.length})</h2>
            </div>
            <span className="co-pill co-pill-neutral">Live Workload</span>
          </div>

          {teams.length ? (
            <div className="co-bar-list">
              {teams.map(team => {
                const openPct = Math.max(8, Math.round(((team.open_cases || 0) / maxTeamOpen) * 100))
                const overdueRatio = team.open_cases > 0
                  ? Math.min(100, Math.round((team.overdue_follow_ups / team.open_cases) * 100))
                  : 0
                return (
                  <div key={team.team_id} className="co-attention-card" style={{ padding: 14 }}>
                    <div className="co-card-head" style={{ marginBottom: 8 }}>
                      <div>
                        <h4 style={{ margin: 0 }}>{team.name}</h4>
                        <span className="co-handle">{team.team_id}</span>
                      </div>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        <span className="co-pill co-pill-info">{team.open_cases} Open</span>
                        <span className={`co-pill ${team.overdue_follow_ups > 0 ? 'co-pill-danger' : 'co-pill-ok'}`}>
                          {team.overdue_follow_ups} Overdue
                        </span>
                      </div>
                    </div>

                    <div className="co-bar-meta" style={{ marginBottom: 6 }}>
                      <span>Due follow-ups: <strong>{team.due_follow_ups}</strong></span>
                      <span>Eligible counsellors: <strong>{team.eligible_counselors.length}</strong></span>
                    </div>

                    <div className="co-bar-track" aria-label={`${team.name} open cases and overdue ratio`}>
                      <div
                        className="co-bar-fill-danger"
                        style={{ width: `${Math.round((openPct * overdueRatio) / 100)}%` }}
                        title={`${team.overdue_follow_ups} overdue follow-ups`}
                      />
                      <div
                        className="co-bar-fill-teal"
                        style={{ width: `${Math.max(4, openPct - Math.round((openPct * overdueRatio) / 100))}%` }}
                        title={`${team.open_cases} open cases`}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">No active support teams found in this programme.</div>
          )}
        </section>

        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">ASSIGNABLE STAFF POOL</span>
              <h2>Eligible Counsellor Owners ({owners.length})</h2>
            </div>
            <span className="co-pill co-pill-neutral">Active Cases</span>
          </div>

          {owners.length ? (
            <div className="co-bar-list">
              {owners.map(owner => {
                const widthPct = Math.max(8, Math.round(((owner.active_case_count || 0) / maxOwnerCases) * 100))
                const teamLabel = owner.team_id ? (teamNameById.get(owner.team_id) ?? owner.team_id) : 'All programme teams'
                return (
                  <div key={`${owner.user_id}-${owner.team_id ?? 'all'}`} className="co-bar-item">
                    <div className="co-bar-meta">
                      <div>
                        <strong>{owner.subject || shortHandle(owner.user_id, 'USR')}</strong>
                        <span style={{ display: 'block', fontSize: 11, color: 'var(--co-ink-muted)' }}>{teamLabel}</span>
                      </div>
                      <span className="co-pill co-pill-neutral">{owner.active_case_count} active</span>
                    </div>
                    <div className="co-bar-track">
                      <div className="co-bar-fill-teal" style={{ width: `${widthPct}%` }} />
                    </div>
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">
              No eligible counsellors currently mapped in this programme scope. Cases can still be assigned or escalated at the team level below.
            </div>
          )}
        </section>
      </div>

      {/* Reassignment & Escalation Candidates Proposal Builder */}
      <section className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">WORKLOAD REBALANCING DRAFT</span>
            <h2>Reassignment &amp; Escalation Candidates ({candidates.length})</h2>
          </div>
          <span className="co-pill co-pill-info">
            Preview Only — Ownership preserved until approval
          </span>
        </div>

        <form onSubmit={e => void createProposal(e)}>
          <div className="co-action-strip">
            <label className="co-field-inline" style={{ minWidth: 220 }}>
              <span>Action Type</span>
              <select
                value={proposalKind}
                onChange={e => setProposalKind(e.target.value as 'bulk_assignment' | 'team_escalation')}
              >
                <option value="bulk_assignment">Bulk Caseload Reassignment</option>
                <option value="team_escalation">Team Escalation</option>
              </select>
            </label>

            <label className="co-field-inline" style={{ flex: '1 1 260px' }}>
              <span>Linked Batch Finding (Optional)</span>
              <select
                value={findingId ? `${findingId}::${findingRevision}` : ''}
                onChange={e => {
                  const val = e.target.value
                  if (!val) {
                    setFindingId('')
                    setFindingRevision('1')
                    return
                  }
                  const [fid, frev] = val.split('::')
                  setFindingId(fid ?? '')
                  setFindingRevision(frev ?? '1')
                }}
              >
                <option value="">None — Direct caseload triage</option>
                {findingOptions.map(f => (
                  <option key={`${f.finding_id}-${f.revision}`} value={`${f.finding_id}::${f.revision}`}>
                    {shortHandle(f.finding_id, 'FND')} · Rev #{f.revision} · {f.title}
                  </option>
                ))}
                {findingId && !linkedFindingMatch && (
                  <option value={`${findingId}::${findingRevision}`}>
                    {shortHandle(findingId, 'FND')} · Rev #{findingRevision}
                  </option>
                )}
              </select>
            </label>

            <label className="co-field-inline" style={{ flex: '1 1 240px' }}>
              <span>Optional Support Outreach Playbook</span>
              <select value={playbookKey} onChange={e => setPlaybookKey(e.target.value)}>
                {PLAYBOOK_OPTIONS.map(opt => (
                  <option key={opt.key || 'none'} value={opt.key}>{opt.label}</option>
                ))}
              </select>
            </label>
          </div>

          <div className="p1-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Include</th>
                  <th>Support Case &amp; Trigger</th>
                  <th>Target Team</th>
                  <th>Target Counsellor</th>
                  <th>Follow-Up</th>
                  <th>Outreach?</th>
                  <th>Synthetic Test Destination</th>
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
                          aria-label={`Include ${shortHandle(cand.case_id, 'CASE')}`}
                          checked={draft.selected}
                          onChange={e => update({ selected: e.target.checked })}
                        />
                      </td>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          {onInspectCase ? (
                            <button
                              type="button"
                              className="co-btn-secondary"
                              style={{ padding: '4px 9px', fontSize: 11, whiteSpace: 'nowrap' }}
                              onClick={() => onInspectCase(cand.case_id)}
                            >
                              {shortHandle(cand.case_id, 'CASE')} →
                            </button>
                          ) : (
                            <span className="co-handle" style={{ whiteSpace: 'nowrap' }}>{shortHandle(cand.case_id, 'CASE')}</span>
                          )}
                          <span className="co-pill co-pill-neutral">Rev #{cand.case_revision}</span>
                          {cand.overdue_follow_ups > 0 && (
                            <span className="co-pill co-pill-danger">{cand.overdue_follow_ups} overdue</span>
                          )}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--co-ink-muted)', marginTop: 4 }}>
                          {humanizeCode(cand.reason)}
                        </div>
                      </td>
                      <td>
                        <select
                          aria-label={`Target team for ${shortHandle(cand.case_id, 'CASE')}`}
                          value={draft.target_team_id}
                          onChange={e => update({ target_team_id: e.target.value })}
                          style={{ width: '100%', maxWidth: 185, height: 34 }}
                        >
                          <option value="">Keep current team</option>
                          {teams.map(t => (
                            <option key={t.team_id} value={t.team_id}>{t.name}</option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <select
                          aria-label={`Target counsellor for ${shortHandle(cand.case_id, 'CASE')}`}
                          value={draft.target_assignee_id}
                          onChange={e => update({ target_assignee_id: e.target.value })}
                          style={{ width: '100%', maxWidth: 195, height: 34 }}
                        >
                          <option value="">Keep / Unassigned</option>
                          {owners.map(o => (
                            <option key={o.user_id} value={o.user_id}>
                              {o.subject}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 5, whiteSpace: 'nowrap' }}>
                          <input
                            type="number"
                            aria-label={`Follow-up days for ${shortHandle(cand.case_id, 'CASE')}`}
                            min="1"
                            max="90"
                            value={draft.follow_up_days}
                            onChange={e => update({ follow_up_days: e.target.value })}
                            style={{ width: 56, height: 34 }}
                          />
                          <span style={{ fontSize: 11, color: 'var(--co-ink-muted)' }}>days</span>
                        </div>
                      </td>
                      <td style={{ textAlign: 'center' }}>
                        <input
                          type="checkbox"
                          aria-label={`Include outreach for ${shortHandle(cand.case_id, 'CASE')}`}
                          checked={draft.include_outreach}
                          onChange={e => update({ include_outreach: e.target.checked })}
                        />
                      </td>
                      <td>
                        <input
                          type="text"
                          aria-label={`Synthetic destination for ${shortHandle(cand.case_id, 'CASE')}`}
                          value={draft.recipient_destination}
                          onChange={e => update({ recipient_destination: e.target.value })}
                          placeholder="learner@cohortops.example"
                          disabled={!draft.include_outreach}
                          style={{ minWidth: 185, width: '100%', height: 34 }}
                        />
                      </td>
                    </tr>
                  )
                }) : (
                  <tr>
                    <td colSpan={7}>No reassignment or escalation candidates right now.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 14, flexWrap: 'wrap', gap: 10 }}>
            <span style={{ fontSize: 12, color: 'var(--co-ink-muted)' }}>
              {selectedCandidatesCount} of {candidates.length} candidate cases included in draft.
            </span>
            <button
              className="co-btn-primary"
              type="submit"
              disabled={loading || !candidates.length || selectedCandidatesCount === 0}
            >
              Create Reviewable Proposal ({selectedCandidatesCount})
            </button>
          </div>
        </form>
      </section>

      {/* Bottom Full-Width Cards: Proposals Approval Queue + Approved Execution Ledger */}
      <div className="co-sub-two">
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">EXPLICIT HUMAN APPROVAL</span>
              <h2>Proposals Queue ({proposals.length})</h2>
            </div>
            <span className="co-pill co-pill-neutral">Human Sign-Off Required</span>
          </div>

          {proposals.length ? (
            <div className="co-stack">
              {proposals.map(prop => {
                const pid = String(prop.id ?? '')
                const content = (prop.content ?? {}) as Data
                const targets = Array.isArray(content.targets) ? (content.targets as Data[]) : []
                const singleEnr = typeof content.enrollment_id === 'string' ? content.enrollment_id : ''
                const targetList = targets.length
                  ? targets
                  : (singleEnr ? [{ enrollment_id: singleEnr, case_id: content.case_id, playbook_key: content.playbook_key }] : [])
                const statusStr = String(prop.status ?? '')
                return (
                  <article className="co-attention-card" key={pid}>
                    <div className="co-card-head" style={{ marginBottom: 8 }}>
                      <div>
                        <span className="co-page-eyebrow">{proposalKindLabel(prop.kind)} · Rev #{String(prop.revision ?? 1)}</span>
                        <h4>Proposal {shortHandle(pid, 'PROP')}</h4>
                      </div>
                      <span className={`co-pill ${statusStr === 'approved' ? 'co-pill-ok' : statusStr === 'draft' ? 'co-pill-warn' : 'co-pill-neutral'}`}>
                        {statusStr === 'draft' ? 'Awaiting Approval' : humanizeCode(statusStr)}
                      </span>
                    </div>

                    <div className="co-meta-strip">
                      <span><strong>Playbook:</strong> {playbookLabel(content.playbook_key)}</span>
                      {content.outreach_config_revision !== undefined && content.outreach_config_revision !== null && (
                        <span><strong>Policy Rev:</strong> #{String(content.outreach_config_revision)}</span>
                      )}
                      <span><strong>Expires:</strong> {formatDateTime(prop.expires_at)}</span>
                    </div>

                    {targetList.length > 0 && statusStr === 'draft' && (
                      <div className="co-checklist" style={{ marginBottom: 12 }}>
                        {targetList.map((t, idx) => {
                          const eid = String(t.enrollment_id ?? '')
                          const checked = Boolean(selectedApprovalTargets[pid]?.[eid])
                          const tTeam = typeof t.target_team_id === 'string'
                            ? (teamNameById.get(t.target_team_id) ?? t.target_team_id)
                            : 'Keep current team'
                          return (
                            <label key={`${eid}-${idx}`} className="co-checklist-row" style={{ cursor: 'pointer' }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  onChange={e =>
                                    setSelectedApprovalTargets(prev => ({
                                      ...prev,
                                      [pid]: { ...(prev[pid] ?? {}), [eid]: e.target.checked },
                                    }))
                                  }
                                />
                                <span className="co-handle">{shortHandle(eid, 'ENR')}</span>
                                {t.case_id ? <span className="co-handle">{shortHandle(t.case_id, 'CASE')}</span> : null}
                                <span style={{ fontSize: 12, color: 'var(--co-ink-secondary)' }}>→ {tTeam}</span>
                              </div>
                              <span className={`co-pill ${t.include_outreach ? 'co-pill-info' : 'co-pill-neutral'}`}>
                                {t.include_outreach ? 'Includes Outreach' : 'Caseload Only'}
                              </span>
                            </label>
                          )
                        })}
                      </div>
                    )}

                    {statusStr === 'draft' && (
                      <button
                        className="co-btn-primary"
                        type="button"
                        disabled={loading}
                        onClick={() => void approveProposal(prop)}
                      >
                        Approve Selected Targets
                      </button>
                    )}
                  </article>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">
              No pending rebalancing or intervention proposals in this programme scope. Select candidate cases above to create a draft proposal.
            </div>
          )}
        </section>

        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">EXECUTION LEDGER &amp; DELIVERY CONFIRMATION</span>
              <h2>Approved Action Commands ({commands.length})</h2>
            </div>
            <span className="co-pill co-pill-neutral">Idempotent Dispatch</span>
          </div>

          {commands.length ? (
            <div className="co-stack">
              {commands.map(cmd => {
                const cmdId = String(cmd.id ?? '')
                const targets = Array.isArray(cmd.targets) ? (cmd.targets as Data[]) : []
                const hasPending = targets.some(t => t.execution_status === 'pending')
                const cmdBadge = executionStatusBadge(cmd.status)
                const counts = (cmd.status_counts ?? {}) as Data
                return (
                  <article className="co-attention-card" key={cmdId}>
                    <div className="co-card-head" style={{ marginBottom: 8 }}>
                      <div>
                        <span className="co-page-eyebrow">{proposalKindLabel(cmd.command_type)}</span>
                        <h4>Command {shortHandle(cmdId, 'CMD')}</h4>
                      </div>
                      <span className={`co-pill ${cmdBadge.cls}`}>{cmdBadge.label}</span>
                    </div>

                    <div className="co-meta-strip">
                      <span><strong>Approval:</strong> {shortHandle(cmd.approval_id, 'APR')}</span>
                      {Object.entries(counts).map(([k, v]) => (
                        <span key={k}><strong>{executionStatusBadge(k).label}:</strong> {String(v ?? 0)}</span>
                      ))}
                      {cmd.outreach_config_revision !== undefined && cmd.outreach_config_revision !== null && (
                        <span><strong>Policy Rev:</strong> #{String(cmd.outreach_config_revision)}</span>
                      )}
                    </div>

                    {hasPending && (
                      <div style={{ marginBottom: 12 }}>
                        <button
                          className="co-btn-primary"
                          type="button"
                          disabled={loading}
                          onClick={() => void dispatchCommand(cmdId)}
                        >
                          Dispatch Pending Actions
                        </button>
                      </div>
                    )}

                    <div className="p1-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Target Case / Enrolment</th>
                            <th>Status</th>
                            <th>Team / Owner</th>
                            <th>Playbook &amp; Delivery Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {targets.map(t => {
                            const tid = String(t.id ?? '')
                            const caseRef = typeof t.case_id === 'string' ? t.case_id : ''
                            const tBadge = executionStatusBadge(t.execution_status)
                            const rec = reconcileInputs[tid] ?? {
                              mode: 'operator_decision',
                              resolution: 'confirmed',
                              note: '',
                            }
                            const updateRec = (patch: Partial<typeof rec>) =>
                              setReconcileInputs(prev => ({ ...prev, [tid]: { ...rec, ...patch } }))
                            const teamLabel = typeof t.target_team_id === 'string'
                              ? (teamNameById.get(t.target_team_id) ?? t.target_team_id)
                              : 'Unchanged'
                            const ownerLabel = typeof t.target_assignee_id === 'string'
                              ? (ownerNameById.get(t.target_assignee_id) ?? shortHandle(t.target_assignee_id, 'USR'))
                              : 'Unassigned'
                            return (
                              <tr key={tid}>
                                <td>
                                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                    <span className="co-handle">{shortHandle(t.enrollment_id, 'ENR')}</span>
                                    {caseRef && onInspectCase ? (
                                      <button
                                        className="co-btn-secondary"
                                        type="button"
                                        style={{ padding: '2px 7px', fontSize: 11, alignSelf: 'flex-start' }}
                                        onClick={() => onInspectCase(caseRef)}
                                      >
                                        {shortHandle(caseRef, 'CASE')} →
                                      </button>
                                    ) : caseRef ? (
                                      <span className="co-handle">{shortHandle(caseRef, 'CASE')}</span>
                                    ) : null}
                                  </div>
                                </td>
                                <td>
                                  <span className={`co-pill ${tBadge.cls}`}>{tBadge.label}</span>
                                  <div style={{ fontSize: 11, color: 'var(--co-ink-muted)', marginTop: 4 }}>
                                    Attempts: {String(t.attempt_count ?? 0)}
                                  </div>
                                </td>
                                <td>
                                  <div>{teamLabel}</div>
                                  <div style={{ fontSize: 11, color: 'var(--co-ink-muted)' }}>{ownerLabel}</div>
                                </td>
                                <td>
                                  <div style={{ fontSize: 12 }}>{playbookLabel(t.playbook_key)}</div>
                                  {t.failure_code || t.reconciliation_note ? (
                                    <div style={{ fontSize: 11, color: 'var(--co-ink-muted)', marginTop: 2 }}>
                                      {String(t.failure_code ?? t.reconciliation_note)}
                                    </div>
                                  ) : null}
                                  {t.execution_status === 'unknown_delivery' && (
                                    <div style={{ marginTop: 8, display: 'grid', gap: 6 }}>
                                      <select
                                        value={rec.mode}
                                        onChange={e => updateRec({ mode: e.target.value })}
                                      >
                                        <option value="operator_decision">Operator Delivery Decision</option>
                                        <option value="query_provider">Query Delivery Provider</option>
                                      </select>
                                      {rec.mode === 'operator_decision' && (
                                        <select
                                          value={rec.resolution}
                                          onChange={e => updateRec({ resolution: e.target.value })}
                                        >
                                          <option value="confirmed">Mark Confirmed Delivered</option>
                                          <option value="failed">Mark Failed</option>
                                          <option value="cancelled">Mark Cancelled</option>
                                        </select>
                                      )}
                                      <input
                                        type="text"
                                        value={rec.note}
                                        placeholder="Confirmation audit note"
                                        onChange={e => updateRec({ note: e.target.value })}
                                      />
                                      <button
                                        className="co-btn-secondary"
                                        type="button"
                                        disabled={loading}
                                        onClick={() => void reconcileTarget(cmdId, tid)}
                                      >
                                        Confirm Delivery Status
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
              })}
            </div>
          ) : (
            <div className="co-empty-box">
              No approved action commands executed in this programme scope yet.
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
