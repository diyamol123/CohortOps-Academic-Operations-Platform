import { useCallback, useMemo, useState, type FormEvent } from 'react'
import { formatDateTime, formatShortDate, humanizeCode, shortHandle } from './enterpriseModel'
import { StatusPill } from './enterpriseShell'

type Data = Record<string, unknown>

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function statusTone(status: unknown): 'ok' | 'warn' | 'danger' | 'info' | 'neutral' {
  const s = String(status ?? '').toLowerCase()
  if (s === 'resolved' || s === 'completed' || s === 'granted' || s === 'delivered') return 'ok'
  if (s === 'awaiting_follow_up' || s === 'pending') return 'warn'
  if (s === 'in_progress' || s === 'assigned' || s === 'new') return 'info'
  if (s === 'revoked' || s === 'denied' || s === 'failed') return 'danger'
  return 'neutral'
}

function isDueOverdue(dueAt: unknown, status: unknown): boolean {
  if (String(status ?? '').toLowerCase() === 'resolved') return false
  if (typeof dueAt !== 'string' || !dueAt) return false
  const ms = Date.parse(dueAt)
  return !Number.isNaN(ms) && ms < Date.now()
}

const DISPOSITION_OPTIONS = [
  'Support provided',
  'Learner confirmed recovery plan',
  'Referred to academic coordinator',
  'Escalated to program lead',
  'Unable to reach after scheduled attempts',
]

const PLAYBOOK_OPTIONS = [
  { key: 'missed_milestone_check_in', label: 'Missed Milestone Check-In' },
  { key: 'counselor_follow_up', label: 'Counselor Assignment Check-In' },
]

export default function CounsellorCaseWorkspace({
  cases,
  learners,
  teams,
  currentUserId,
  selectedCaseDetail,
  casePlanDraft,
  loading,
  canCreateCase,
  onSelectCase,
  onRefreshCases,
  onCreateCase,
  onCaseAction,
  onPatchFollowUp,
  onPrepareBrief,
  onSaveConsent,
  onDraftPlan,
  onApprovePlan,
  onDispatchCommand,
}: {
  cases: Data[]
  learners: Data[]
  teams: Data[]
  currentUserId: string
  selectedCaseDetail: Data | null
  casePlanDraft: Data | null
  loading: boolean
  canCreateCase: boolean
  onSelectCase: (caseId: string) => void
  onRefreshCases: () => void
  onCreateCase: (enrollmentId: string, concernText: string) => Promise<void>
  onCaseAction: (payload: {
    caseId: string
    programId: string
    expectedRevision: number
    action: string
    team_id?: string
    assignee_id?: string
    reason?: string
    disposition?: string
    follow_up_title?: string
    follow_up_due_at?: string
  }) => Promise<void>
  onPatchFollowUp: (payload: {
    followUpId: string
    programId: string
    expectedRevision: number
    status: string
  }) => Promise<void>
  onPrepareBrief: (runId: string, programId: string) => Promise<void>
  onSaveConsent: (payload: {
    enrollmentId: string
    programId: string
    channel: string
    consentStatus: string
    destination: string
  }) => Promise<void>
  onDraftPlan: (payload: {
    caseId: string
    programId: string
    playbookKey: string
    destination: string
  }) => Promise<void>
  onApprovePlan: () => Promise<void>
  onDispatchCommand: (commandId: string) => Promise<void>
}) {
  const [queueFilter, setQueueFilter] = useState<'open' | 'overdue' | 'new' | 'resolved'>('open')
  const [searchQuery, setSearchQuery] = useState('')
  const [showCreateForm, setShowCreateForm] = useState(false)
  const [newEnrollmentId, setNewEnrollmentId] = useState('')
  const [newConcern, setNewConcern] = useState('')

  const [assignTeamId, setAssignTeamId] = useState('')
  const [disposition, setDisposition] = useState(DISPOSITION_OPTIONS[0])
  const [reopenReason, setReopenReason] = useState('')
  const [followUpTitle, setFollowUpTitle] = useState('')
  const [followUpDue, setFollowUpDue] = useState('')

  const [consentChannel, setConsentChannel] = useState('synthetic_outreach')
  const [consentStatus, setConsentStatus] = useState('granted')
  const [consentDestination, setConsentDestination] = useState('')
  const [playbookKey, setPlaybookKey] = useState('missed_milestone_check_in')

  const teamNameById = useMemo(() => {
    const m = new Map<string, string>()
    teams.forEach(t => {
      if (typeof t.team_id === 'string' && typeof t.name === 'string') {
        m.set(t.team_id, t.name)
      }
    })
    return m
  }, [teams])

  const counselorNameById = useMemo(() => {
    const m = new Map<string, string>()
    teams.forEach(t => {
      asArray(t.eligible_counselors).forEach(ec => {
        if (typeof ec.user_id === 'string' && typeof ec.subject === 'string') {
          m.set(ec.user_id, ec.subject)
        }
      })
    })
    return m
  }, [teams])

  const resolveTeamLabel = useCallback(
    (teamId: unknown): string => {
      if (typeof teamId !== 'string' || !teamId.trim()) return 'Unassigned'
      return teamNameById.get(teamId) ?? teamId
    },
    [teamNameById],
  )

  const resolveOwnerLabel = useCallback(
    (assigneeId: unknown, teamId?: unknown): string => {
      if (typeof assigneeId === 'string' && assigneeId.trim()) {
        const matched = counselorNameById.get(assigneeId)
        if (matched) return matched
        if (/^[0-9a-f-]{32,}$/i.test(assigneeId.trim())) {
          return shortHandle(assigneeId, 'ADV')
        }
        return assigneeId
      }
      if (typeof teamId === 'string' && teamId.trim()) {
        return resolveTeamLabel(teamId)
      }
      return 'Unassigned'
    },
    [counselorNameById, resolveTeamLabel],
  )

  const sortedCases = useMemo(() => {
    return [...cases].sort((a, b) => {
      const aResolved = String(a.status ?? '') === 'resolved'
      const bResolved = String(b.status ?? '') === 'resolved'
      if (aResolved !== bResolved) return aResolved ? 1 : -1
      const aOverdue = isDueOverdue(a.due_at, a.status)
      const bOverdue = isDueOverdue(b.due_at, b.status)
      if (aOverdue !== bOverdue) return aOverdue ? -1 : 1
      const aDue = typeof a.due_at === 'string' ? Date.parse(a.due_at) : Number.MAX_SAFE_INTEGER
      const bDue = typeof b.due_at === 'string' ? Date.parse(b.due_at) : Number.MAX_SAFE_INTEGER
      return aDue - bDue
    })
  }, [cases])

  const counts = useMemo(() => {
    const open = cases.filter(c => String(c.status ?? '') !== 'resolved').length
    const overdue = cases.filter(c => isDueOverdue(c.due_at, c.status)).length
    const newCount = cases.filter(c => String(c.status ?? '') === 'new').length
    const resolved = cases.filter(c => String(c.status ?? '') === 'resolved').length
    return { open, overdue, newCount, resolved }
  }, [cases])

  const filteredQueue = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return sortedCases.filter(c => {
      const st = String(c.status ?? '').toLowerCase()
      if (queueFilter === 'open' && st === 'resolved') return false
      if (queueFilter === 'overdue' && !isDueOverdue(c.due_at, st)) return false
      if (queueFilter === 'new' && st !== 'new') return false
      if (queueFilter === 'resolved' && st !== 'resolved') return false
      if (!q) return true
      return (
        String(c.concern ?? '').toLowerCase().includes(q) ||
        shortHandle(c.id, 'CASE').toLowerCase().includes(q) ||
        String(c.team_id ?? '').toLowerCase().includes(q) ||
        String(c.assignee_id ?? '').toLowerCase().includes(q)
      )
    })
  }, [sortedCases, queueFilter, searchQuery])

  const activeCase = (selectedCaseDetail?.case ?? null) as Data | null
  const activeCaseId = typeof activeCase?.id === 'string' ? activeCase.id : ''
  const activeProgramId = typeof activeCase?.program_id === 'string' ? activeCase.program_id : ''
  const activeEnrollmentId = typeof activeCase?.enrollment_id === 'string' ? activeCase.enrollment_id : ''
  const activeStatus = String(activeCase?.status ?? '').toLowerCase()
  const activeRevision = Number(activeCase?.revision ?? 1)

  const briefs = asArray(selectedCaseDetail?.briefs)
  const agentRuns = asArray(selectedCaseDetail?.agent_runs)
  const followUps = asArray(selectedCaseDetail?.follow_ups)
  const consents = asArray(selectedCaseDetail?.consents)
  const interventions = asArray(selectedCaseDetail?.interventions)
  const commands = asArray(selectedCaseDetail?.action_commands)
  const events = asArray(selectedCaseDetail?.events)

  async function handleCreateSubmit(e: FormEvent) {
    e.preventDefault()
    if (!newEnrollmentId || !newConcern.trim()) return
    await onCreateCase(newEnrollmentId, newConcern.trim())
    setNewConcern('')
    setShowCreateForm(false)
  }

  async function handleAddFollowUp(e: FormEvent) {
    e.preventDefault()
    if (!activeCaseId || !followUpTitle.trim()) return
    await onCaseAction({
      caseId: activeCaseId,
      programId: activeProgramId,
      expectedRevision: activeRevision,
      action: 'follow_up',
      follow_up_title: followUpTitle.trim(),
      follow_up_due_at: followUpDue ? new Date(followUpDue).toISOString() : undefined,
    })
    setFollowUpTitle('')
    setFollowUpDue('')
  }

  async function handleConsentSubmit(e: FormEvent) {
    e.preventDefault()
    if (!activeEnrollmentId || !activeProgramId) return
    await onSaveConsent({
      enrollmentId: activeEnrollmentId,
      programId: activeProgramId,
      channel: consentChannel,
      consentStatus,
      destination: consentDestination.trim(),
    })
  }

  async function handleDraftSubmit(e: FormEvent) {
    e.preventDefault()
    if (!activeCaseId || !activeProgramId || !playbookKey) return
    await onDraftPlan({
      caseId: activeCaseId,
      programId: activeProgramId,
      playbookKey,
      destination: consentDestination.trim(),
    })
  }

  return (
    <div>
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">COUNSELLOR DAILY SUPPORT QUEUE</span>
          <h1 className="co-page-title">Learner Cases &amp; Guided Briefs</h1>
          <p className="co-page-subtitle">
            Prioritized caseload sorted by overdue follow-ups, evidence-grounded briefs, consent checks, and structured next actions.
          </p>
        </div>
        <div className="co-scope-actions">
          <button type="button" className="co-btn-secondary" disabled={loading} onClick={onRefreshCases}>
            Refresh Queue
          </button>
          {canCreateCase && (
            <button
              type="button"
              className="co-btn-primary"
              onClick={() => setShowCreateForm(prev => !prev)}
            >
              {showCreateForm ? 'Close Intake Form' : '+ Open Support Case'}
            </button>
          )}
        </div>
      </div>

      {showCreateForm && (
        <section className="co-card" style={{ marginBottom: 16 }}>
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">NEW SUPPORT CASE INTAKE</span>
              <h3>Open Scoped Case for Enrolled Learner</h3>
            </div>
          </div>
          <form className="co-action-strip" style={{ marginBottom: 0 }} onSubmit={e => void handleCreateSubmit(e)}>
            <label className="co-field-inline" style={{ minWidth: 250 }}>
              Learner Enrolment
              <select
                required
                value={newEnrollmentId}
                onChange={e => setNewEnrollmentId(e.target.value)}
              >
                <option value="">Select enrolled learner…</option>
                {learners.map((l, idx) => (
                  <option key={idx} value={String(l.enrollment_id ?? '')}>
                    {shortHandle(l.learner_id, 'LRN')} · Enrolment {shortHandle(l.enrollment_id, 'ENR')}
                  </option>
                ))}
              </select>
            </label>
            <label className="co-field-inline" style={{ flex: '1 1 280px' }}>
              Observed Support Concern
              <input
                required
                value={newConcern}
                onChange={e => setNewConcern(e.target.value)}
                placeholder="e.g. Missed two lab milestone deadlines"
              />
            </label>
            <button type="submit" className="co-btn-primary" disabled={loading || !newEnrollmentId}>
              Create Case
            </button>
          </form>
        </section>
      )}

      <div className="co-filter-row">
        <div className="co-seg-tabs" role="group" aria-label="Filter support queue">
          <button
            type="button"
            className={`co-seg-tab ${queueFilter === 'open' ? 'active' : ''}`}
            onClick={() => setQueueFilter('open')}
          >
            All Open ({counts.open})
          </button>
          <button
            type="button"
            className={`co-seg-tab ${queueFilter === 'overdue' ? 'active' : ''}`}
            onClick={() => setQueueFilter('overdue')}
          >
            Overdue ({counts.overdue})
          </button>
          <button
            type="button"
            className={`co-seg-tab ${queueFilter === 'new' ? 'active' : ''}`}
            onClick={() => setQueueFilter('new')}
          >
            New Intake ({counts.newCount})
          </button>
          <button
            type="button"
            className={`co-seg-tab ${queueFilter === 'resolved' ? 'active' : ''}`}
            onClick={() => setQueueFilter('resolved')}
          >
            Resolved ({counts.resolved})
          </button>
        </div>

        <input
          type="search"
          aria-label="Search cases by handle, concern, or owner"
          className="co-search-input"
          placeholder="Search case, concern, team…"
          value={searchQuery}
          onChange={e => setSearchQuery(e.target.value)}
        />
      </div>

      <div className="co-split-master-detail">
        {/* Left Priority Queue */}
        <section className="co-card" aria-label="Prioritized case queue">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">PRIORITY QUEUE</span>
              <h2>Support Cases ({filteredQueue.length})</h2>
            </div>
          </div>

          {filteredQueue.length ? (
            <div className="co-master-list">
              {filteredQueue.map((c, idx) => {
                const cId = String(c.id ?? '')
                const overdue = isDueOverdue(c.due_at, c.status)
                const isSelected = cId === activeCaseId
                const ownerLabel = resolveOwnerLabel(c.assignee_id, c.team_id)

                return (
                  <button
                    key={cId || idx}
                    type="button"
                    className={`co-master-item ${isSelected ? 'active' : ''}`}
                    disabled={loading}
                    onClick={() => cId && onSelectCase(cId)}
                  >
                    <div className="co-card-head" style={{ marginBottom: 4 }}>
                      <span className="co-handle">{shortHandle(cId, 'CASE')}</span>
                      <div className="p1-heading-actions">
                        {overdue && <StatusPill tone="danger">Overdue</StatusPill>}
                        <StatusPill tone={statusTone(c.status)}>{humanizeCode(c.status)}</StatusPill>
                      </div>
                    </div>
                    <h3>{String(c.concern ?? 'Learner support case')}</h3>
                    <p className="co-attention-stats" style={{ marginBottom: 0 }}>
                      Owner: <strong>{ownerLabel}</strong>
                      {c.due_at ? ` · Due ${formatShortDate(c.due_at)}` : ''}
                    </p>
                  </button>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">No support cases match the active priority filter.</div>
          )}
        </section>

        {/* Right Case Detail & Action Workspace */}
        <section className="co-card" aria-label="Selected support case workspace">
          {activeCase ? (
            <>
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">
                    CASE WORKSPACE · {shortHandle(activeCaseId, 'CASE')} · REVISION #{activeRevision}
                  </span>
                  <h2>{String(activeCase.concern ?? 'Learner Case')}</h2>
                </div>
                <div className="p1-heading-actions">
                  {isDueOverdue(activeCase.due_at, activeStatus) && (
                    <StatusPill tone="danger">Follow-Up Overdue</StatusPill>
                  )}
                  <StatusPill tone={statusTone(activeStatus)}>{humanizeCode(activeStatus)}</StatusPill>
                </div>
              </div>

              <div className="co-meta-strip">
                <span>
                  <strong>Team:</strong> {resolveTeamLabel(activeCase.team_id)}
                </span>
                <span>
                  <strong>Assignee:</strong>{' '}
                  {activeCase.assignee_id ? resolveOwnerLabel(activeCase.assignee_id) : 'Unassigned'}
                </span>
                <span>
                  <strong>Due Date:</strong> {formatShortDate(activeCase.due_at)}
                </span>
                <span>
                  <strong>Updated:</strong> {formatDateTime(activeCase.updated_at)}
                </span>
              </div>

              {/* Guided State Transition Controls (zero raw Case UUID / Revision / Action value inputs!) */}
              <div className="co-action-strip" role="region" aria-label="Guided workflow actions">
                {activeStatus === 'new' && (
                  <>
                    <label className="co-field-inline">
                      Assign Team (optional)
                      <select value={assignTeamId} onChange={e => setAssignTeamId(e.target.value)}>
                        <option value="">Assign to myself ({shortHandle(currentUserId, 'USR')})</option>
                        {teams.map((t, idx) => (
                          <option key={idx} value={String(t.team_id ?? '')}>
                            {String(t.name ?? t.team_id ?? 'Team')}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      className="co-btn-primary"
                      disabled={loading}
                      onClick={() =>
                        void onCaseAction({
                          caseId: activeCaseId,
                          programId: activeProgramId,
                          expectedRevision: activeRevision,
                          action: 'assign',
                          ...(assignTeamId
                            ? { team_id: assignTeamId }
                            : { assignee_id: currentUserId }),
                        })
                      }
                    >
                      Assign Case
                    </button>
                  </>
                )}

                {activeStatus === 'assigned' && (
                  <button
                    type="button"
                    className="co-btn-primary"
                    disabled={loading}
                    onClick={() =>
                      void onCaseAction({
                        caseId: activeCaseId,
                        programId: activeProgramId,
                        expectedRevision: activeRevision,
                        action: 'start',
                      })
                    }
                  >
                    Start Active Review
                  </button>
                )}

                {(activeStatus === 'assigned' ||
                  activeStatus === 'in_progress' ||
                  activeStatus === 'awaiting_follow_up') && (
                  <>
                    <label className="co-field-inline" style={{ minWidth: 220 }}>
                      Resolution Disposition
                      <select value={disposition} onChange={e => setDisposition(e.target.value)}>
                        {DISPOSITION_OPTIONS.map(opt => (
                          <option key={opt} value={opt}>{opt}</option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      className="co-btn-secondary"
                      disabled={loading}
                      onClick={() =>
                        void onCaseAction({
                          caseId: activeCaseId,
                          programId: activeProgramId,
                          expectedRevision: activeRevision,
                          action: 'resolve',
                          disposition,
                        })
                      }
                    >
                      Resolve Case
                    </button>
                  </>
                )}

                {activeStatus === 'resolved' && (
                  <>
                    <label className="co-field-inline" style={{ flex: '1 1 220px' }}>
                      Reason to Reopen
                      <input
                        value={reopenReason}
                        onChange={e => setReopenReason(e.target.value)}
                        placeholder="e.g. Renewed milestone concern reported"
                      />
                    </label>
                    <button
                      type="button"
                      className="co-btn-primary"
                      disabled={loading || !reopenReason.trim()}
                      onClick={() => {
                        void onCaseAction({
                          caseId: activeCaseId,
                          programId: activeProgramId,
                          expectedRevision: activeRevision,
                          action: 'reopen',
                          reason: reopenReason.trim(),
                        })
                        setReopenReason('')
                      }}
                    >
                      Reopen Case
                    </button>
                  </>
                )}
              </div>

              {/* Section 1: Grounded Counsellor Brief */}
              <div style={{ marginBottom: 18 }}>
                <div className="co-card-head" style={{ marginBottom: 8 }}>
                  <div>
                    <span className="co-page-eyebrow">EVIDENCE-GROUNDED SUMMARY</span>
                    <h3>Counsellor Case Brief</h3>
                  </div>
                </div>

                {agentRuns.some(r => String(r.status ?? '') === 'validated') && briefs.length === 0 && (
                  <div className="co-banner co-banner-info">
                    <span>A grounded investigation run is ready to assemble into an immutable Case Brief.</span>
                    <button
                      type="button"
                      className="co-btn-primary"
                      disabled={loading}
                      onClick={() => {
                        const readyRun = agentRuns.find(r => typeof r.id === 'string')
                        if (readyRun?.id) {
                          void onPrepareBrief(String(readyRun.id), String(readyRun.program_id ?? activeProgramId))
                        }
                      }}
                    >
                      Prepare Case Brief
                    </button>
                  </div>
                )}

                {briefs.length ? (
                  <div className="co-stack">
                    {briefs.map((brief, bIdx) => {
                      const content = (brief.brief_content ?? {}) as Data
                      const expl = (content.provider_explanation ?? null) as Data | null
                      const evidenceRefs = asArray(brief.evidence_refs)
                      const gaps = Array.isArray(content.evidence_gaps) ? (content.evidence_gaps as string[]) : []
                      const limitations = Array.isArray(content.limitations) ? (content.limitations as string[]) : []

                      return (
                        <article key={String(brief.id ?? bIdx)} className="p3-card">
                          <div className="co-card-head" style={{ marginBottom: 8 }}>
                            <div>
                              <span className="co-page-eyebrow">BRIEF REVISION #{String(brief.case_revision ?? 1)}</span>
                              <h4 style={{ margin: '2px 0 0', fontSize: 14 }}>
                                Grounded Context · {shortHandle(brief.id, 'BRF')}
                              </h4>
                            </div>
                            <StatusPill tone={(brief.provider_executed || brief.generation_mode === 'provider_explained') ? 'ok' : 'info'}>
                              {(brief.provider_executed || brief.generation_mode === 'provider_explained')
                                ? 'AI-Assisted · Verified'
                                : 'Verified Deterministic Brief'}
                            </StatusPill>
                          </div>

                          {expl && (
                            <div style={{ marginBottom: 10 }}>
                              <p style={{ margin: '0 0 6px', fontSize: 13 }}>{String(expl.summary ?? '')}</p>
                              {Array.isArray(expl.reasons) && expl.reasons.length > 0 && (
                                <ul className="p3-list">
                                  {(expl.reasons as string[]).map((item, idx) => (
                                    <li key={idx}>{item}</li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          )}

                          {evidenceRefs.length > 0 && (
                            <div style={{ fontSize: 12, marginTop: 8 }}>
                              <strong>Supporting Citations ({evidenceRefs.length}):</strong>{' '}
                              {evidenceRefs.map((ref, idx) => (
                                <span key={idx} className="co-pill co-pill-neutral" style={{ marginRight: 6 }}>
                                  {humanizeCode(ref.source_type)} · Rev {String(ref.revision ?? 1)}
                                </span>
                              ))}
                            </div>
                          )}

                          {(gaps.length > 0 || limitations.length > 0) && (
                            <p className="p1-muted" style={{ marginTop: 8, marginBottom: 0 }}>
                              {[...gaps, ...limitations].join(' ')}
                            </p>
                          )}
                        </article>
                      )
                    })}
                  </div>
                ) : (
                  <div className="co-empty-box" style={{ padding: 14 }}>
                    No Case Brief generated yet for this case. Standard case timeline and activity records remain active below.
                  </div>
                )}
              </div>

              {/* Section 2: Interactive Follow-Up Tasks (P1-GAP-005 Closed cleanly) */}
              <div style={{ marginBottom: 18 }}>
                <div className="co-card-head" style={{ marginBottom: 8 }}>
                  <div>
                    <span className="co-page-eyebrow">NEXT SCHEDULED WORK</span>
                    <h3>Follow-Up Tasks ({followUps.length})</h3>
                  </div>
                </div>

                <div className="co-checklist">
                  {followUps.length ? (
                    followUps.map((fu, idx) => {
                      const fuId = String(fu.id ?? '')
                      const fuStatus = String(fu.status ?? '')
                      const fuRev = Number(fu.revision ?? 1)
                      const overdue = isDueOverdue(fu.due_at, fuStatus === 'completed' ? 'resolved' : 'open')
                      return (
                        <div key={fuId || idx} className="co-checklist-row">
                          <div>
                            <strong style={{ fontSize: 13, display: 'block' }}>{String(fu.title ?? 'Follow-up')}</strong>
                            <span className={`p1-muted ${overdue ? 'co-due-overdue' : ''}`}>
                              {fu.due_at ? `Due ${formatShortDate(fu.due_at)}` : 'No due date'} · Rev {fuRev}
                            </span>
                          </div>
                          <div className="p1-heading-actions">
                            <StatusPill tone={statusTone(fuStatus)}>{humanizeCode(fuStatus)}</StatusPill>
                            {fuId && fuStatus !== 'completed' && fuStatus !== 'cancelled' && (
                              <button
                                type="button"
                                className="co-btn-secondary"
                                disabled={loading}
                                onClick={() =>
                                  void onPatchFollowUp({
                                    followUpId: fuId,
                                    programId: activeProgramId,
                                    expectedRevision: fuRev,
                                    status: 'completed',
                                  })
                                }
                              >
                                Mark Complete
                              </button>
                            )}
                          </div>
                        </div>
                      )
                    })
                  ) : (
                    <div className="co-empty-box" style={{ padding: 12 }}>
                      No follow-up tasks scheduled yet for this case.
                    </div>
                  )}
                </div>

                {activeStatus !== 'resolved' && (
                  <form className="co-action-strip" style={{ marginTop: 10 }} onSubmit={e => void handleAddFollowUp(e)}>
                    <label className="co-field-inline" style={{ flex: '1 1 200px' }}>
                      New Follow-Up Task
                      <input
                        required
                        value={followUpTitle}
                        onChange={e => setFollowUpTitle(e.target.value)}
                        placeholder="e.g. Confirm Week 4 assignment submission"
                      />
                    </label>
                    <label className="co-field-inline">
                      Due Date (optional)
                      <input
                        type="date"
                        value={followUpDue}
                        onChange={e => setFollowUpDue(e.target.value)}
                      />
                    </label>
                    <button type="submit" className="co-btn-secondary" disabled={loading || !followUpTitle.trim()}>
                      + Schedule Follow-Up
                    </button>
                  </form>
                )}
              </div>

              {/* Section 3: Outreach Consent & Controlled Playbook Planning */}
              <div className="co-sub-two" style={{ marginBottom: 18 }}>
                <article className="p3-card">
                  <span className="co-page-eyebrow">CONSENT GUARDRAIL</span>
                  <h4 style={{ margin: '4px 0 8px' }}>Outreach Consent</h4>
                  {consents.length ? (
                    <div className="co-checklist" style={{ marginBottom: 10 }}>
                      {consents.map((c, idx) => (
                        <div key={idx} className="co-checklist-row" style={{ background: '#ffffff' }}>
                          <div>
                            <strong style={{ fontSize: 12 }}>{humanizeCode(c.channel)}</strong>
                            <div className="p1-muted">{c.recipient_destination ? String(c.recipient_destination) : 'No destination'}</div>
                          </div>
                          <StatusPill tone={statusTone(c.consent_status)}>{humanizeCode(c.consent_status)}</StatusPill>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="p1-muted">No outreach consent recorded yet (external sends remain blocked).</p>
                  )}

                  <form className="p1-form" onSubmit={e => void handleConsentSubmit(e)}>
                    <label>
                      Channel
                      <select value={consentChannel} onChange={e => setConsentChannel(e.target.value)}>
                        <option value="synthetic_outreach">Synthetic Outreach (Demo / Test)</option>
                        <option value="email">Institutional Email</option>
                        <option value="sms">SMS Notification</option>
                      </select>
                    </label>
                    <label>
                      Consent Status
                      <select value={consentStatus} onChange={e => setConsentStatus(e.target.value)}>
                        <option value="granted">Granted</option>
                        <option value="pending">Pending</option>
                        <option value="denied">Denied</option>
                        <option value="revoked">Revoked</option>
                      </select>
                    </label>
                    <label>
                      Synthetic Destination (.example / synthetic:)
                      <input
                        value={consentDestination}
                        onChange={e => setConsentDestination(e.target.value)}
                        placeholder="learner@cohortops.example"
                      />
                    </label>
                    <button type="submit" className="co-btn-secondary" disabled={loading}>
                      Save Consent
                    </button>
                  </form>
                </article>

                <article className="p3-card">
                  <span className="co-page-eyebrow">HUMAN-APPROVED OUTREACH</span>
                  <h4 style={{ margin: '4px 0 8px' }}>Coordinate Learner Support</h4>
                  <form className="p1-form" onSubmit={e => void handleDraftSubmit(e)}>
                    <label>
                      Support Playbook
                      <select value={playbookKey} onChange={e => setPlaybookKey(e.target.value)}>
                        {PLAYBOOK_OPTIONS.map(p => (
                          <option key={p.key} value={p.key}>{p.label}</option>
                        ))}
                      </select>
                    </label>
                    <button type="submit" className="co-btn-primary" disabled={loading}>
                      Draft Support Outreach Plan
                    </button>
                  </form>

                  {casePlanDraft && (
                    <div className="p3-card" style={{ marginTop: 12, background: '#ffffff' }}>
                      <StatusPill tone={(casePlanDraft.content as Data | undefined)?.eligible_for_outreach ? 'ok' : 'warn'}>
                        {(casePlanDraft.content as Data | undefined)?.eligible_for_outreach
                          ? 'Consent Verified · Ready for Approval'
                          : 'Consent Warning · Review Before Approval'}
                      </StatusPill>
                      <p className="p1-muted" style={{ margin: '8px 0' }}>
                        Policy Revision #{String(casePlanDraft.configuration_revision ?? 1)}
                      </p>
                      <button
                        type="button"
                        className="co-btn-primary"
                        disabled={loading}
                        onClick={() => void onApprovePlan()}
                      >
                        Approve &amp; Bind Outreach Command
                      </button>
                    </div>
                  )}

                  {commands.length > 0 && (
                    <div className="co-checklist" style={{ marginTop: 12 }}>
                      {commands.map((cmd, idx) => (
                        <div key={idx} className="co-checklist-row" style={{ background: '#ffffff' }}>
                          <div>
                            <strong style={{ fontSize: 12 }}>{humanizeCode(cmd.command_type)}</strong>
                            <div className="p1-muted">{shortHandle(cmd.id, 'CMD')}</div>
                          </div>
                          <div className="p1-heading-actions">
                            <StatusPill tone={statusTone(cmd.status)}>{humanizeCode(cmd.status)}</StatusPill>
                            {asArray(cmd.targets).some(t => t.execution_status === 'pending') && (
                              <button
                                type="button"
                                className="co-btn-primary"
                                disabled={loading}
                                onClick={() => void onDispatchCommand(String(cmd.id))}
                              >
                                Dispatch Pending Outreach
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </article>
              </div>

              {/* Section 4: Interventions & Clean Chronological Case Timeline (no raw JSON dumps!) */}
              <div>
                <div className="co-card-head" style={{ marginBottom: 8 }}>
                  <div>
                    <span className="co-page-eyebrow">AUDIT &amp; INTERVENTION LEDGER</span>
                    <h3>Case Activity &amp; Interventions ({events.length})</h3>
                  </div>
                </div>

                {interventions.length > 0 && (
                  <div className="co-checklist" style={{ marginBottom: 12 }}>
                    {interventions.map((intv, idx) => (
                      <div key={idx} className="co-checklist-row">
                        <div>
                          <strong style={{ fontSize: 13 }}>{humanizeCode(intv.intervention_type)}</strong>
                          <div className="p1-muted">
                            Consent: {humanizeCode(intv.consent_status)} · Updated {formatDateTime(intv.updated_at)}
                          </div>
                        </div>
                        <StatusPill tone={statusTone(intv.delivery_status)}>
                          {humanizeCode(intv.delivery_status)}
                        </StatusPill>
                      </div>
                    ))}
                  </div>
                )}

                {events.length ? (
                  <ul className="co-timeline-list">
                    {events.map((ev, idx) => (
                      <li key={String(ev.id ?? idx)} className="co-timeline-item">
                        <time>
                          {formatDateTime(ev.occurred_at)} · Rev #{String(ev.revision ?? 1)}
                        </time>
                        <strong>
                          {humanizeCode(ev.event_type)}
                          {ev.to_status
                            ? ` (${humanizeCode(ev.from_status)} → ${humanizeCode(ev.to_status)})`
                            : ''}
                        </strong>
                        {Boolean(ev.reason) && <span>{String(ev.reason)}</span>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="co-empty-box" style={{ padding: 12 }}>
                    No case timeline events recorded yet.
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="co-empty-box">
              Select a support case on the left to inspect its grounded brief, follow-ups, consent, and timeline.
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
