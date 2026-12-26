import { useMemo, useState } from 'react'
import { formatDateTime, humanizeCode, shortHandle } from './enterpriseModel'
import { StatusPill } from './enterpriseShell'

type Data = Record<string, unknown>

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function asNum(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function coveragePill(status: unknown): { label: string; tone: 'ok' | 'warn' | 'danger' } {
  if (status === 'complete') return { label: 'Verified Data', tone: 'ok' }
  if (status === 'partial') return { label: 'Partial Feed', tone: 'warn' }
  return { label: 'Incomplete Feed', tone: 'danger' }
}

export default function BatchAlertsWorkspace({
  findings,
  selectedFindingId,
  selectedFindingRevision,
  membersDetail,
  programName,
  cohortName,
  loading,
  onSelectFinding,
  onPlanCapacity,
  onOpenCase,
  onOpenLearner,
}: {
  findings: Data[]
  selectedFindingId: string
  selectedFindingRevision: string
  membersDetail: Data | null
  programName: string
  cohortName: string
  loading: boolean
  onSelectFinding: (findingId: string, revision: string) => void
  onPlanCapacity: (findingId: string, revision: string) => void
  onOpenCase: (caseId: string) => void
  onOpenLearner: (learnerId: string) => void
}) {
  const [coverageFilter, setCoverageFilter] = useState<'all' | 'complete' | 'gaps'>('all')
  const [memberSegment, setMemberSegment] = useState<'all' | 'unassigned' | 'supported'>('all')
  const [searchQuery, setSearchQuery] = useState('')

  const filteredFindings = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return findings.filter(item => {
      const cov = String(item.coverage_status ?? '')
      if (coverageFilter === 'complete' && cov !== 'complete') return false
      if (coverageFilter === 'gaps' && cov === 'complete') return false
      if (!q) return true
      const concern = String(item.concern ?? '').toLowerCase()
      const cName = String(item.cohort_name ?? '').toLowerCase()
      return concern.includes(q) || cName.includes(q)
    })
  }, [findings, coverageFilter, searchQuery])

  const activeFinding = useMemo(
    () =>
      findings.find(
        f =>
          String(f.finding_id ?? '') === selectedFindingId &&
          String(f.revision ?? '1') === selectedFindingRevision,
      ) ??
      findings.find(f => String(f.finding_id ?? '') === selectedFindingId) ??
      filteredFindings[0] ??
      null,
    [findings, filteredFindings, selectedFindingId, selectedFindingRevision],
  )

  const members = useMemo(() => asArray(membersDetail?.members), [membersDetail])
  const hasActiveCase = (m: Data) =>
    asArray(m.existing_cases).some(c => String(c.status ?? '').toLowerCase() !== 'resolved')
  const supportedMembers = useMemo(
    () => members.filter(m => hasActiveCase(m)),
    [members],
  )
  const unassignedMembers = useMemo(
    () => members.filter(m => !hasActiveCase(m)),
    [members],
  )

  const visibleMembers =
    memberSegment === 'unassigned'
      ? unassignedMembers
      : memberSegment === 'supported'
        ? supportedMembers
        : members

  const freshness = (membersDetail?.evidence_freshness ?? null) as Data | null
  const activeInv = (activeFinding?.investigation ?? null) as Data | null
  const activeExpl = (activeInv?.explanation ?? null) as Data | null
  const activeCov = coveragePill(
    freshness?.coverage_status ?? activeFinding?.coverage_status,
  )
  const activeFindingId = String(activeFinding?.finding_id ?? selectedFindingId ?? '')
  const activeFindingRev = String(activeFinding?.revision ?? selectedFindingRevision ?? '1')

  const gapCount = findings.filter(f => f.coverage_status !== 'complete').length

  return (
    <div>
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">BATCH CONCERNS &amp; COHORT INVESTIGATION</span>
          <h1 className="co-page-title">Batch Alerts &amp; Affected Populations</h1>
          <p className="co-page-subtitle">
            Inspect surfaced cohort concerns, verify supporting evidence &amp; feed quality, and separate unassigned learners from active support cases.
          </p>
        </div>
        {activeFindingId && (
          <button
            type="button"
            className="co-btn-primary"
            disabled={loading}
            onClick={() => onPlanCapacity(activeFindingId, activeFindingRev)}
          >
            Plan Team Support →
          </button>
        )}
      </div>

      {/* Top Segmented Filter Bar (Blackboard Ultra & Civitas inspired) */}
      <div className="co-filter-row">
        <div className="co-seg-tabs" role="group" aria-label="Filter batch alerts by feed quality">
          <button
            type="button"
            className={`co-seg-tab ${coverageFilter === 'all' ? 'active' : ''}`}
            onClick={() => setCoverageFilter('all')}
          >
            All Concerns ({findings.length})
          </button>
          <button
            type="button"
            className={`co-seg-tab ${coverageFilter === 'complete' ? 'active' : ''}`}
            onClick={() => setCoverageFilter('complete')}
          >
            Verified Data ({findings.length - gapCount})
          </button>
          <button
            type="button"
            className={`co-seg-tab ${coverageFilter === 'gaps' ? 'active' : ''}`}
            onClick={() => setCoverageFilter('gaps')}
          >
            Partial / Incomplete ({gapCount})
          </button>
        </div>

        <input
          type="search"
          aria-label="Filter concerns or cohort name"
          className="co-search-input"
          placeholder="Search concern or cohort…"
          value={searchQuery}
          onChange={e => setSearchQuery(e.target.value)}
        />
      </div>

      <div className="co-split-master-detail">
        {/* Left Master Queue */}
        <section className="co-card" aria-label="Surfaced cohort findings">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">FLAGGED CONCERNS</span>
              <h2>Cohorts &amp; Signals ({filteredFindings.length})</h2>
            </div>
          </div>

          {filteredFindings.length ? (
            <div className="co-master-list">
              {filteredFindings.map((item, idx) => {
                const fId = String(item.finding_id ?? '')
                const fRev = String(item.revision ?? '1')
                const isActive = fId === activeFindingId && fRev === activeFindingRev
                const cov = coveragePill(item.coverage_status)
                const cohortLabel =
                  typeof item.cohort_name === 'string' && item.cohort_name.trim()
                    ? item.cohort_name
                    : cohortName || programName || 'Programme Scope'
                const affected = asNum(item.visible_affected_count)
                const openCount = asNum(item.open_case_count)
                const unassigned = asNum(item.without_case_count)

                return (
                  <button
                    key={`${fId}-${idx}`}
                    type="button"
                    className={`co-master-item ${isActive ? 'active' : ''}`}
                    disabled={!fId || loading}
                    onClick={() => fId && onSelectFinding(fId, fRev)}
                  >
                    <div className="co-card-head" style={{ marginBottom: 4 }}>
                      <span className="co-page-eyebrow">{cohortLabel}</span>
                      <StatusPill tone={cov.tone}>{cov.label}</StatusPill>
                    </div>
                    <h3>{String(item.concern ?? 'Academic signal')}</h3>
                    <p className="co-attention-stats" style={{ marginBottom: 0 }}>
                      <strong>{affected}</strong> affected · {openCount} in support ·{' '}
                      <strong>{unassigned}</strong> needing review
                    </p>
                  </button>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">No batch alerts match the active filter criteria.</div>
          )}
        </section>

        {/* Right Detail Panel */}
        <section className="co-card" aria-label="Selected batch investigation details">
          {activeFinding ? (
            <>
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">
                    {(typeof activeFinding.cohort_name === 'string' && activeFinding.cohort_name.trim())
                      || cohortName
                      || programName
                      || 'Programme Scope'}{' '}
                    · Rule Revision #{String(activeFinding.policy_revision ?? 1)}
                  </span>
                  <h2>{String(activeFinding.concern ?? 'Batch Investigation')}</h2>
                </div>
                <StatusPill tone={activeCov.tone}>{activeCov.label}</StatusPill>
              </div>

              <div className="co-meta-strip">
                <span>
                  <strong>Snapshot:</strong>{' '}
                  {formatDateTime(membersDetail?.snapshot_at ?? freshness?.measured_at)}
                </span>
                <span>
                  <strong>Source Watermark:</strong>{' '}
                  {String(freshness?.source_watermark ?? activeFinding.source_watermark ?? 'Verified batch feed')}
                </span>
                <span>
                  <strong>Finding Ref:</strong> {shortHandle(activeFindingId, 'FND')} (Rev {activeFindingRev})
                </span>
              </div>

              {activeCov.tone !== 'ok' && (
                <div className="co-banner co-banner-warn" role="status">
                  <span>
                    <strong>Data Completeness Caution:</strong> Evidence feed status is{' '}
                    <strong>{activeCov.label}</strong>. Review missing attendance or activity records before triggering outreach.
                  </span>
                </div>
              )}

              {membersDetail?.visibility_reduced === true && (
                <div className="co-banner co-banner-info" role="status">
                  <span>
                    Showing only learners permitted by your current institutional &amp; programme access scope.
                  </span>
                </div>
              )}

              <div className="co-mini-stats">
                <div className="co-mini-stat">
                  <span>Visible Affected</span>
                  <strong>{membersDetail ? asNum(membersDetail.visible_count) : asNum(activeFinding.visible_affected_count)}</strong>
                </div>
                <div className="co-mini-stat">
                  <span>Already In Support</span>
                  <strong>{membersDetail ? supportedMembers.length : asNum(activeFinding.open_case_count)}</strong>
                </div>
                <div className="co-mini-stat">
                  <span>Needs Assignment Review</span>
                  <strong>{membersDetail ? unassignedMembers.length : asNum(activeFinding.without_case_count)}</strong>
                </div>
              </div>

              {activeExpl && (
                <div className="p3-card" style={{ marginBottom: 16 }}>
                  <div className="co-card-head" style={{ marginBottom: 6 }}>
                    <span className="co-page-eyebrow">GROUNDED INVESTIGATION SUMMARY</span>
                    {Boolean(activeInv?.status) && (
                      <StatusPill tone={activeInv?.status === 'validated' ? 'ok' : 'warn'}>
                        {humanizeCode(activeInv?.status)}
                      </StatusPill>
                    )}
                  </div>
                  <p style={{ margin: '0 0 8px', fontSize: 13 }}>{String(activeExpl.summary ?? '')}</p>
                  {Array.isArray(activeExpl.reasons) && activeExpl.reasons.length > 0 && (
                    <ul className="p3-list" style={{ marginBottom: 4 }}>
                      {(activeExpl.reasons as string[]).map((r, rIdx) => (
                        <li key={rIdx}>{r}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              <div className="co-filter-row" style={{ marginTop: 8 }}>
                <div className="co-seg-tabs" role="group" aria-label="Segment affected learners">
                  <button
                    type="button"
                    className={`co-seg-tab ${memberSegment === 'all' ? 'active' : ''}`}
                    onClick={() => setMemberSegment('all')}
                  >
                    All Affected ({members.length})
                  </button>
                  <button
                    type="button"
                    className={`co-seg-tab ${memberSegment === 'unassigned' ? 'active' : ''}`}
                    onClick={() => setMemberSegment('unassigned')}
                  >
                    Needs Assignment Review ({unassignedMembers.length})
                  </button>
                  <button
                    type="button"
                    className={`co-seg-tab ${memberSegment === 'supported' ? 'active' : ''}`}
                    onClick={() => setMemberSegment('supported')}
                  >
                    Already In Support ({supportedMembers.length})
                  </button>
                </div>

                {activeFindingId && (
                  <button
                    type="button"
                    className="co-btn-secondary"
                    disabled={loading}
                    onClick={() => onSelectFinding(activeFindingId, activeFindingRev)}
                  >
                    {loading ? 'Refreshing…' : 'Reload Members'}
                  </button>
                )}
              </div>

              {membersDetail ? (
                <div className="p1-table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Learner Reference</th>
                        <th>Enrolment</th>
                        <th>Current Support Case</th>
                        <th>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleMembers.length ? (
                        visibleMembers.map((m, idx) => {
                          const lId = String(m.learner_id ?? '')
                          const eId = String(m.enrollment_id ?? '')
                          const cases = asArray(m.existing_cases)
                          const activeCase = cases.find(
                            c => String(c.status ?? '').toLowerCase() !== 'resolved',
                          )
                          const displayCase = activeCase ?? cases[0] ?? null
                          const activeCaseId = typeof activeCase?.id === 'string' ? activeCase.id : ''
                          const fallbackCaseId = typeof displayCase?.id === 'string' ? displayCase.id : ''
                          return (
                            <tr key={`${eId}-${idx}`}>
                              <td>
                                <span className="co-handle" title={`Learner UUID: ${lId} · Enrollment UUID: ${eId}`}>
                                  {shortHandle(lId, 'LRN')}
                                </span>
                                <div className="p1-muted">Enrolment {shortHandle(eId, 'ENR')}</div>
                              </td>
                              <td>
                                <StatusPill tone={m.enrollment_status === 'active' ? 'ok' : 'neutral'}>
                                  {humanizeCode(m.enrollment_status)}
                                </StatusPill>
                              </td>
                              <td>
                                {displayCase ? (
                                  <div>
                                    <StatusPill tone={activeCase ? 'info' : 'neutral'}>
                                      {humanizeCode(displayCase.status)}
                                    </StatusPill>{' '}
                                    <span style={{ fontSize: 12 }}>
                                      {String(displayCase.concern ?? '')}
                                    </span>
                                  </div>
                                ) : (
                                  <StatusPill tone="warn">No Active Case</StatusPill>
                                )}
                              </td>
                              <td>
                                <div className="p1-heading-actions">
                                  <button
                                    type="button"
                                    className="co-btn-secondary"
                                    disabled={!lId || loading}
                                    onClick={() => onOpenLearner(lId)}
                                  >
                                    Learner 360
                                  </button>
                                  {activeCaseId ? (
                                    <button
                                      type="button"
                                      className="co-btn-primary"
                                      disabled={loading}
                                      onClick={() => onOpenCase(activeCaseId)}
                                    >
                                      Open Case →
                                    </button>
                                  ) : (
                                    <>
                                      {fallbackCaseId && (
                                        <button
                                          type="button"
                                          className="co-btn-secondary"
                                          disabled={loading}
                                          onClick={() => onOpenCase(fallbackCaseId)}
                                        >
                                          View History
                                        </button>
                                      )}
                                      <button
                                        type="button"
                                        className="co-btn-primary"
                                        disabled={!activeFindingId || loading}
                                        onClick={() => onPlanCapacity(activeFindingId, activeFindingRev)}
                                      >
                                        Plan Support →
                                      </button>
                                    </>
                                  )}
                                </div>
                              </td>
                            </tr>
                          )
                        })
                      ) : (
                        <tr>
                          <td colSpan={4}>
                            No learners match this segmentation tab in the selected finding.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="co-empty-box">
                  Select a flagged concern on the left to inspect affected learners and case coverage.
                </div>
              )}
            </>
          ) : (
            <div className="co-empty-box">
              No cohort findings are available in the selected institution or programme scope.
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
