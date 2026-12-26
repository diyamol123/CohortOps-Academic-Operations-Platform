import { useMemo, useState } from 'react'
import {
  formatDateTime,
  formatShortDate,
  humanizeCode,
  type ScopeInstitution,
  shortHandle,
} from './enterpriseModel'
import { StatusPill } from './enterpriseShell'

type Data = Record<string, unknown>

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function resolveNames(
  institutions: ScopeInstitution[],
  institutionId: string,
  programId: unknown,
  cohortId: unknown,
): { programName: string; cohortName: string } {
  const inst = institutions.find(i => i.id === institutionId)
  const prog = inst?.programs.find(p => p.id === String(programId ?? ''))
  const coh = prog?.cohorts.find(c => c.id === String(cohortId ?? ''))
  return {
    programName: prog?.name ?? shortHandle(programId, 'PRG'),
    cohortName: coh ? `${coh.name} (${coh.academic_year})` : shortHandle(cohortId, 'COH'),
  }
}

export default function LearnerDirectoryAndProfile({
  institutions,
  institutionId,
  learners,
  cases,
  selectedLearnerId,
  learnerProfile,
  learnerConsents,
  loading,
  onRefresh,
  onExportCsv,
  onSelectLearner,
  onCloseProfile,
  onOpenCase,
}: {
  institutions: ScopeInstitution[]
  institutionId: string
  learners: Data[]
  cases: Data[]
  selectedLearnerId: string
  learnerProfile: Data | null
  learnerConsents: Data[]
  loading: boolean
  onRefresh: () => void
  onExportCsv: () => void
  onSelectLearner: (learnerId: string) => void
  onCloseProfile: () => void
  onOpenCase: (caseId: string) => void
}) {
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'with_cases'>('all')
  const [searchQuery, setSearchQuery] = useState('')

  const casesByEnrollment = useMemo(() => {
    const map: Record<string, Data[]> = {}
    cases.forEach(c => {
      const eId = String(c.enrollment_id ?? '')
      if (!eId) return
      map[eId] = map[eId] ? [...map[eId], c] : [c]
    })
    return map
  }, [cases])

  const filteredLearners = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return learners.filter(row => {
      const eId = String(row.enrollment_id ?? '')
      const lId = String(row.learner_id ?? '')
      const lStatus = String(row.learner_status ?? '')
      const rowCases = casesByEnrollment[eId] ?? []
      if (statusFilter === 'active' && lStatus !== 'active') return false
      if (statusFilter === 'with_cases' && rowCases.length === 0) return false
      if (!q) return true
      const names = resolveNames(institutions, institutionId, row.program_id, row.cohort_id)
      return (
        shortHandle(lId, 'LRN').toLowerCase().includes(q) ||
        lId.toLowerCase().includes(q) ||
        names.programName.toLowerCase().includes(q) ||
        names.cohortName.toLowerCase().includes(q)
      )
    })
  }, [learners, statusFilter, searchQuery, casesByEnrollment, institutions, institutionId])

  const profileLearner = (learnerProfile?.learner ?? null) as Data | null
  const profileEnrollments = asArray(learnerProfile?.enrollments)
  const profileSignals = asArray(learnerProfile?.signals)
  const profileRevisions = asArray(learnerProfile?.learning_event_revisions)

  const relatedCases = useMemo(() => {
    const eIds = new Set(profileEnrollments.map(e => String(e.id ?? '')))
    return cases.filter(c => eIds.has(String(c.enrollment_id ?? '')))
  }, [profileEnrollments, cases])

  // Aggregate activity counts by month/day label from recorded revisions (zero fabricated metrics)
  const activityBuckets = useMemo(() => {
    const map = new Map<string, number>()
    const ordered = [...profileRevisions].reverse().slice(-8)
    ordered.forEach(rev => {
      const label = formatShortDate(rev.occurred_at).split(',')[0]
      map.set(label, (map.get(label) ?? 0) + 1)
    })
    return Array.from(map.entries()).map(([label, count]) => ({ label, count }))
  }, [profileRevisions])

  const maxBucket = Math.max(1, ...activityBuckets.map(b => b.count))

  return (
    <div>
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">LEARNER DIRECTORY &amp; STUDENT 360</span>
          <h1 className="co-page-title">
            {profileLearner ? `Learner 360 · ${shortHandle(profileLearner.id, 'LRN')}` : 'Learner Directory'}
          </h1>
          <p className="co-page-subtitle">
            Pseudonymized learner roster synced read-only from your institutional source, with one-click academic &amp; support history.
          </p>
        </div>
        <div className="co-scope-actions">
          {profileLearner && (
            <button type="button" className="co-btn-secondary" onClick={onCloseProfile}>
              ← Back to Directory
            </button>
          )}
          <button
            type="button"
            className="co-btn-secondary"
            disabled={loading || !institutionId}
            onClick={onRefresh}
          >
            {loading ? 'Loading…' : 'Refresh Directory'}
          </button>
          <button
            type="button"
            className="co-btn-primary"
            disabled={loading || !institutionId}
            onClick={onExportCsv}
          >
            Export Directory CSV
          </button>
        </div>
      </div>

      {profileLearner ? (
        <div className="co-profile-grid">
          {/* Left Context Rail (Civitas Unified Student Profile + Ellucian Summary style) */}
          <aside className="co-stack">
            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">PSEUDONYMIZED LEARNER</span>
                  <h2>{shortHandle(profileLearner.id, 'LRN')}</h2>
                </div>
                <StatusPill tone={profileLearner.status === 'active' ? 'ok' : 'neutral'}>
                  {humanizeCode(profileLearner.status)}
                </StatusPill>
              </div>
              <p className="p1-muted" style={{ marginTop: 0 }}>
                Reference records minimize student PII. Created {formatShortDate(profileLearner.created_at)}.
              </p>

              <h3 style={{ fontSize: 13, margin: '14px 0 8px' }}>Enrolments ({profileEnrollments.length})</h3>
              <div className="co-master-list">
                {profileEnrollments.map((enr, idx) => {
                  const names = resolveNames(institutions, institutionId, enr.program_id, enr.cohort_id)
                  return (
                    <div key={String(enr.id ?? idx)} className="p3-card" style={{ padding: 12 }}>
                      <div className="co-card-head" style={{ marginBottom: 4 }}>
                        <span className="co-handle">{shortHandle(enr.id, 'ENR')}</span>
                        <StatusPill tone={enr.status === 'active' ? 'ok' : 'neutral'}>
                          {humanizeCode(enr.status)}
                        </StatusPill>
                      </div>
                      <strong style={{ display: 'block', fontSize: 13 }}>{names.programName}</strong>
                      <span className="p1-muted">{names.cohortName} · Started {formatShortDate(enr.start_at)}</span>
                    </div>
                  )
                })}
              </div>
            </section>

            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">COMMUNICATION GOVERNANCE</span>
                  <h3>Outreach Consent</h3>
                </div>
              </div>
              {learnerConsents.length ? (
                <div className="co-master-list">
                  {learnerConsents.map((c, idx) => (
                    <div key={idx} className="p3-card" style={{ padding: 10 }}>
                      <div className="co-card-head" style={{ marginBottom: 4 }}>
                        <strong style={{ fontSize: 12 }}>{humanizeCode(c.channel)}</strong>
                        <StatusPill tone={c.consent_status === 'granted' ? 'ok' : 'warn'}>
                          {humanizeCode(c.consent_status)}
                        </StatusPill>
                      </div>
                      <span className="p1-muted">
                        {c.recipient_destination ? String(c.recipient_destination) : 'No destination set'}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="co-empty-box" style={{ padding: 12 }}>
                  No explicit outreach consent record set (fails closed for automated sending).
                </div>
              )}
            </section>

            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">SUPPORT HISTORY</span>
                  <h3>Related Cases ({relatedCases.length})</h3>
                </div>
              </div>
              {relatedCases.length ? (
                <div className="co-master-list">
                  {relatedCases.map((c, idx) => (
                    <div key={String(c.id ?? idx)} className="p3-card" style={{ padding: 12 }}>
                      <div className="co-card-head" style={{ marginBottom: 6 }}>
                        <span className="co-handle">{shortHandle(c.id, 'CASE')}</span>
                        <StatusPill tone={c.status === 'resolved' ? 'ok' : 'info'}>
                          {humanizeCode(c.status)}
                        </StatusPill>
                      </div>
                      <p style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600 }}>
                        {String(c.concern ?? '')}
                      </p>
                      <button
                        type="button"
                        className="co-btn-primary"
                        onClick={() => onOpenCase(String(c.id ?? ''))}
                      >
                        Open Case Workspace →
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="co-empty-box" style={{ padding: 12 }}>
                  No support cases linked to visible enrolments.
                </div>
              )}
            </section>
          </aside>

          {/* Center Pane: Spotlight KPIs, Activity Rhythm Bar & Surfaced Signals */}
          <div className="co-stack">
            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">ACADEMIC SPOTLIGHT</span>
                  <h2>Learner Overview Metrics</h2>
                </div>
              </div>
              <div className="co-spotlight-grid">
                <div className="co-spotlight-tile">
                  <span>Active Enrolments</span>
                  <strong>{profileEnrollments.filter(e => e.status === 'active').length}</strong>
                </div>
                <div className="co-spotlight-tile">
                  <span>Support Signals Detected</span>
                  <strong>{profileSignals.length}</strong>
                </div>
                <div className="co-spotlight-tile">
                  <span>Learning Event Revisions</span>
                  <strong>{profileRevisions.length}</strong>
                </div>
                <div className="co-spotlight-tile">
                  <span>Tracked Support Cases</span>
                  <strong>{relatedCases.length}</strong>
                </div>
              </div>

              <span className="co-page-eyebrow">RECORDED ACTIVITY CADENCE</span>
              <h3 style={{ fontSize: 14, margin: '4px 0 8px' }}>Learning Events Over Recent Dates</h3>
              {activityBuckets.length ? (
                <div className="co-spark-wrap" aria-label="Recorded learning event revisions chart">
                  {activityBuckets.map((b, idx) => (
                    <div key={idx} className="co-spark-col" title={`${b.label}: ${b.count} event(s)`}>
                      <div
                        className="co-spark-bar"
                        style={{ height: `${Math.max(18, Math.round((b.count / maxBucket) * 100))}%` }}
                      />
                      <span>{b.label}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="co-empty-box" style={{ padding: 14 }}>
                  No learning event revisions recorded in visible scope yet.
                </div>
              )}
            </section>

            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">CONCERN INDICATORS</span>
                  <h2>Surfaced Signals ({profileSignals.length})</h2>
                </div>
              </div>
              {profileSignals.length ? (
                <div className="co-master-list">
                  {profileSignals.map((sig, idx) => (
                    <div key={String(sig.id ?? idx)} className="p3-card" style={{ padding: 12 }}>
                      <div className="co-card-head" style={{ marginBottom: 4 }}>
                        <strong style={{ fontSize: 13 }}>{String(sig.concern ?? 'Academic signal')}</strong>
                        <StatusPill tone={sig.coverage_status === 'complete' ? 'ok' : 'warn'}>
                          {sig.coverage_status === 'complete' ? 'Verified Data' : humanizeCode(sig.coverage_status)}
                        </StatusPill>
                      </div>
                      <span className="p1-muted">
                        Measured {formatDateTime(sig.measured_at)} · Policy Rev #{String(sig.policy_revision ?? 1)}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="co-empty-box" style={{ padding: 14 }}>
                  No individual learner signals recorded.
                </div>
              )}
            </section>
          </div>

          {/* Right Pane: Clean Chronological Activity Changelog */}
          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">LEARNING EVENT CHANGELOG</span>
                <h2>Recent Academic Activity</h2>
              </div>
            </div>
            {profileRevisions.length ? (
              <ul className="co-timeline-list">
                {profileRevisions.slice(0, 12).map((rev, idx) => {
                  const prov = (rev.provenance ?? {}) as Data
                  const sourceName =
                    typeof prov.source === 'string' ? humanizeCode(prov.source) : 'Verified Sync'
                  return (
                    <li key={String(rev.id ?? idx)} className="co-timeline-item">
                      <time>{formatDateTime(rev.occurred_at)}</time>
                      <strong>{humanizeCode(rev.kind)} · Rev {String(rev.revision ?? 1)}</strong>
                      <span>Source: {sourceName}</span>
                    </li>
                  )
                })}
              </ul>
            ) : (
              <div className="co-empty-box" style={{ padding: 14 }}>
                No learning activity revisions recorded yet for this learner.
              </div>
            )}
          </section>
        </div>
      ) : (
        <>
          <div className="co-filter-row">
            <div className="co-seg-tabs" role="group" aria-label="Filter learners">
              <button
                type="button"
                className={`co-seg-tab ${statusFilter === 'all' ? 'active' : ''}`}
                onClick={() => setStatusFilter('all')}
              >
                All Learners ({learners.length})
              </button>
              <button
                type="button"
                className={`co-seg-tab ${statusFilter === 'active' ? 'active' : ''}`}
                onClick={() => setStatusFilter('active')}
              >
                Active Enrolments
              </button>
              <button
                type="button"
                className={`co-seg-tab ${statusFilter === 'with_cases' ? 'active' : ''}`}
                onClick={() => setStatusFilter('with_cases')}
              >
                With Tracked Cases
              </button>
            </div>

            <input
              type="search"
              aria-label="Search learner handle, programme, or cohort"
              className="co-search-input"
              placeholder="Search handle, programme, cohort…"
              value={searchQuery}
              onChange={e => setSearchQuery(e.target.value)}
            />
          </div>

          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">VISIBLE ROSTER ({filteredLearners.length})</span>
                <h2>Active Learner Enrolments</h2>
              </div>
            </div>
            <div className="p1-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Learner Reference</th>
                    <th>Programme &amp; Cohort</th>
                    <th>Status</th>
                    <th>Enrolled Since</th>
                    <th>Support Cases</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredLearners.length ? (
                    filteredLearners.map((row, idx) => {
                      const lId = String(row.learner_id ?? '')
                      const eId = String(row.enrollment_id ?? '')
                      const names = resolveNames(institutions, institutionId, row.program_id, row.cohort_id)
                      const rowCases = casesByEnrollment[eId] ?? []
                      const activeCase = rowCases.find(
                        c => String(c.status ?? '').toLowerCase() !== 'resolved',
                      )
                      const isSelected = lId === selectedLearnerId

                      return (
                        <tr key={`${eId}-${idx}`}>
                          <td>
                            <span className="co-handle" title={`Learner UUID: ${lId} · Enrollment UUID: ${eId}`}>
                              {shortHandle(lId, 'LRN')}
                            </span>
                            <div className="p1-muted">Enrolment {shortHandle(eId, 'ENR')}</div>
                          </td>
                          <td>
                            <strong style={{ fontSize: 13 }}>{names.programName}</strong>
                            <div className="p1-muted">{names.cohortName}</div>
                          </td>
                          <td>
                            <StatusPill tone={row.enrollment_status === 'active' ? 'ok' : 'neutral'}>
                              {humanizeCode(row.enrollment_status)}
                            </StatusPill>
                          </td>
                          <td>{formatShortDate(row.start_at)}</td>
                          <td>
                            {activeCase ? (
                              <StatusPill tone="info">
                                {humanizeCode(activeCase.status)} · {String(activeCase.concern ?? '')}
                              </StatusPill>
                            ) : rowCases.length > 0 ? (
                              <StatusPill tone="ok">{rowCases.length} Resolved</StatusPill>
                            ) : (
                              <span className="p1-muted">No open case</span>
                            )}
                          </td>
                          <td>
                            <button
                              type="button"
                              className={isSelected ? 'co-btn-primary' : 'co-btn-secondary'}
                              disabled={!lId || loading}
                              onClick={() => onSelectLearner(lId)}
                            >
                              Open Learner 360 →
                            </button>
                          </td>
                        </tr>
                      )
                    })
                  ) : (
                    <tr>
                      <td colSpan={6}>No learner enrolments match your active scope or search filter.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  )
}
