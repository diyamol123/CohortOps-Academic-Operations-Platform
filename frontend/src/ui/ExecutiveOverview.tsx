import { type EnterpriseTab } from './enterpriseModel'
import { StatusPill } from './enterpriseShell'

type Data = Record<string, unknown>

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function asNum(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function coverageMeta(status: unknown): {
  label: string
  tone: 'ok' | 'warn' | 'danger'
} {
  if (status === 'complete') return { label: 'Verified Data', tone: 'ok' }
  if (status === 'partial') return { label: 'Partial Feed', tone: 'warn' }
  return { label: 'Incomplete Feed', tone: 'danger' }
}

export default function ExecutiveOverview({
  summary,
  findings,
  capacity,
  outcomes,
  feedHealth,
  programName,
  cohortName,
  loading,
  onNavigateTab,
  onNavigateAdminSources,
  onOpenFinding,
}: {
  summary: Data | null
  findings: Data[]
  capacity: Data | null
  outcomes: Data | null
  feedHealth: Data | null
  programName: string
  cohortName: string
  loading: boolean
  onNavigateTab: (tab: EnterpriseTab) => void
  onNavigateAdminSources: () => void
  onOpenFinding: (findingId: string, revision: string) => void
}) {
  const learnersCount = asNum(summary?.learners)
  const activeEnrollments = asNum(summary?.active_enrollments)
  const openCasesCount = asNum(summary?.open_cases)
  const openFollowUpsCount = asNum(summary?.open_follow_ups)
  const capacityTeams = asArray(capacity?.teams)
  const overdueFollowUps = capacity ? asNum(capacity.overdue_follow_ups_total) : openFollowUpsCount
  const dueFollowUps = capacity ? asNum(capacity.due_follow_ups_total ?? openFollowUpsCount) : openFollowUpsCount

  const totalWithoutCase = findings.reduce((acc, f) => acc + asNum(f.without_case_count), 0)
  const completeFindings = findings.filter(f => f.coverage_status === 'complete').length
  const partialFindings = findings.filter(f => f.coverage_status === 'partial').length
  const incompleteFindings = findings.filter(
    f => f.coverage_status !== 'complete' && f.coverage_status !== 'partial',
  ).length

  const sortedFindings = [...findings].sort((a, b) => {
    const diffUnassigned = asNum(b.without_case_count) - asNum(a.without_case_count)
    if (diffUnassigned !== 0) return diffUnassigned
    return asNum(b.visible_affected_count) - asNum(a.visible_affected_count)
  })

  const healthItems = asArray(feedHealth?.items)
  const freshFeeds = healthItems.filter(item => item.status === 'fresh').length
  const staleOrFailedFeeds = healthItems.filter(item => item.status !== 'fresh').length

  const maxAffected = Math.max(1, ...findings.map(f => asNum(f.visible_affected_count)))

  const crossProgram = asArray(outcomes?.cross_program_summary)
  const completeLearnersOut = asNum(outcomes?.complete_coverage_learners)
  const confirmedContacts = asNum(outcomes?.confirmed_contacts_count)
  const observedReengagements = asNum(outcomes?.observed_reengagements_count)
  const hasCoverageWarning = partialFindings + incompleteFindings > 0 || staleOrFailedFeeds > 0

  return (
    <div>
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">EXECUTIVE &amp; ACADEMIC OPERATIONS OVERVIEW</span>
          <h1 className="co-page-title">
            {cohortName || programName || 'Institutional Operations'}
          </h1>
          <p className="co-page-subtitle">
            Prioritized cohort alerts, active support coverage, workload balance, and data freshness across your permitted scope.
          </p>
        </div>
        <div className="co-scope-actions">
          <button
            type="button"
            className="co-btn-secondary"
            onClick={() => onNavigateTab('cases')}
          >
            Open Support Queue ({openCasesCount})
          </button>
          <button
            type="button"
            className="co-btn-primary"
            onClick={() => onNavigateTab('findings')}
          >
            Review All Batch Alerts ({findings.length})
          </button>
        </div>
      </div>

      {/* 4 Clickable Executive KPI Cards (Salesforce Insights + Product Bible drill-downs) */}
      <div className="co-kpi-grid">
        <button
          type="button"
          className="co-kpi-card"
          onClick={() => onNavigateTab('learners')}
          disabled={loading && !summary}
        >
          <span className="co-kpi-label">Active Learners in Scope</span>
          <strong className="co-kpi-value">{summary ? learnersCount : '—'}</strong>
          <span className="co-kpi-foot">
            {summary ? `${activeEnrollments} active enrolments · Open Directory →` : 'Loading scope…'}
          </span>
        </button>

        <button
          type="button"
          className="co-kpi-card"
          onClick={() => onNavigateTab('cases')}
          disabled={loading && !summary}
        >
          <span className="co-kpi-label">Open Support Cases</span>
          <strong className="co-kpi-value">{summary ? openCasesCount : '—'}</strong>
          <span className="co-kpi-foot">
            {summary ? `${openFollowUpsCount} open follow-up task(s) · View Cases →` : 'Loading scope…'}
          </span>
        </button>

        <button
          type="button"
          className="co-kpi-card"
          onClick={() => onNavigateTab('capacity')}
          disabled={loading && !summary}
        >
          <span className="co-kpi-label">
            {capacity ? 'Overdue Follow-Ups' : 'Open Follow-Up Tasks'}
          </span>
          <strong className="co-kpi-value">{summary || capacity ? overdueFollowUps : '—'}</strong>
          <span className="co-kpi-foot">
            {capacity
              ? `${capacityTeams.length} team(s) monitored · Review Workload →`
              : 'Select programme to review workload →'}
          </span>
        </button>

        <button
          type="button"
          className="co-kpi-card"
          onClick={() => onNavigateTab('findings')}
          disabled={loading && !summary}
        >
          <span className="co-kpi-label">Batch Alerts Active</span>
          <strong className="co-kpi-value">{summary ? findings.length : '—'}</strong>
          <span className="co-kpi-foot">
            {totalWithoutCase > 0
              ? `${totalWithoutCase} learner(s) needing review →`
              : 'All flagged learners in active cases →'}
          </span>
        </button>
      </div>

      {hasCoverageWarning && (
        <div className="co-banner co-banner-warn" role="status">
          <div>
            <strong>Data Coverage Notice:</strong>{' '}
            {partialFindings + incompleteFindings > 0
              ? `${partialFindings + incompleteFindings} surfaced concern group(s) rely on partial or incomplete source feeds. Verify feed completeness before treating gaps as student disengagement.`
              : `${staleOrFailedFeeds} data source feed(s) report stale or failed refresh status.`}
          </div>
          <button
            type="button"
            className="co-btn-secondary"
            onClick={onNavigateAdminSources}
          >
            Inspect Source Health
          </button>
        </div>
      )}

      {/* Main 2-Column Split: Visual Analytics (Left) + Needs Attention Today (Right) */}
      <div className="co-overview-split">
        <div className="co-stack">
          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">CONCERN DISTRIBUTION &amp; CASE COVERAGE</span>
                <h2>Active Signals by Support Status</h2>
              </div>
              <StatusPill tone={totalWithoutCase > 0 ? 'warn' : 'ok'}>
                {totalWithoutCase > 0 ? `${totalWithoutCase} Unassigned` : '100% Case Coverage'}
              </StatusPill>
            </div>

            {findings.length ? (
              <>
                <div className="co-bar-list">
                  {sortedFindings.slice(0, 6).map((f, idx) => {
                    const total = asNum(f.visible_affected_count)
                    const inCase = asNum(f.open_case_count)
                    const unassigned = asNum(f.without_case_count)
                    const cov = coverageMeta(f.coverage_status)
                    const inCasePct = Math.round((inCase / maxAffected) * 100)
                    const unassignedPct = Math.round((unassigned / maxAffected) * 100)
                    return (
                      <div className="co-bar-item" key={String(f.finding_id ?? idx)}>
                        <div className="co-bar-meta">
                          <strong>{String(f.concern ?? 'Academic signal')}</strong>
                          <span>
                            {total} affected ({inCase} in support · {unassigned} unassigned) ·{' '}
                            <StatusPill tone={cov.tone}>{cov.label}</StatusPill>
                          </span>
                        </div>
                        <div className="co-bar-track" aria-label={`${String(f.concern ?? '')}: ${total} affected`}>
                          {inCase > 0 && (
                            <div
                              className="co-bar-fill-teal"
                              style={{ width: `${Math.max(4, inCasePct)}%` }}
                              title={`${inCase} in active support`}
                            />
                          )}
                          {unassigned > 0 && (
                            <div
                              className="co-bar-fill-amber"
                              style={{ width: `${Math.max(4, unassignedPct)}%` }}
                              title={`${unassigned} needing assignment`}
                            />
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
                <div className="co-legend">
                  <span className="co-legend-item">
                    <span className="co-swatch" style={{ background: 'var(--co-brand-teal)' }} />
                    In Active Support ({findings.reduce((a, f) => a + asNum(f.open_case_count), 0)})
                  </span>
                  <span className="co-legend-item">
                    <span className="co-swatch" style={{ background: '#d97706' }} />
                    Needs Case Assignment ({totalWithoutCase})
                  </span>
                  <span className="co-legend-item">
                    Verified Feeds: {completeFindings} · Partial: {partialFindings} · Incomplete: {incompleteFindings}
                  </span>
                </div>
              </>
            ) : (
              <div className="co-empty-box">
                No surfaced cohort findings in the current institution/programme selection.
              </div>
            )}
          </section>

          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">TEAM WORKLOAD &amp; PROGRAMME SNAPSHOT</span>
                <h2>Operational Balance Across Scope</h2>
              </div>
              <button
                type="button"
                className="co-btn-secondary"
                onClick={() => onNavigateTab(capacityTeams.length ? 'capacity' : 'outcomes')}
              >
                {capacityTeams.length ? 'Manage Workload →' : 'View Outcomes →'}
              </button>
            </div>

            {capacityTeams.length > 0 ? (
              <div className="co-bar-list">
                {capacityTeams.map((team, idx) => {
                  const open = asNum(team.open_cases)
                  const overdue = asNum(team.overdue_follow_ups)
                  const due = asNum(team.due_follow_ups)
                  const denom = Math.max(1, open, overdue + due)
                  return (
                    <div className="co-bar-item" key={String(team.team_id ?? idx)}>
                      <div className="co-bar-meta">
                        <strong>{String(team.name ?? 'Support Team')}</strong>
                        <span>
                          {open} open cases · {due} due · {overdue} overdue
                        </span>
                      </div>
                      <div className="co-bar-track">
                        <div
                          className="co-bar-fill-slate"
                          style={{ width: `${Math.min(100, Math.round((open / denom) * 100))}%` }}
                          title={`${open} open cases`}
                        />
                        {overdue > 0 && (
                          <div
                            className="co-bar-fill-danger"
                            style={{ width: `${Math.min(100, Math.round((overdue / denom) * 100))}%` }}
                            title={`${overdue} overdue follow-ups`}
                          />
                        )}
                      </div>
                    </div>
                  )
                })}
              </div>
            ) : crossProgram.length > 0 ? (
              <div className="co-bar-list">
                {crossProgram.map((row, idx) => (
                  <div className="co-bar-item" key={idx}>
                    <div className="co-bar-meta">
                      <strong>{String(row.program_name ?? 'Programme')}</strong>
                      <span>
                        {asNum(row.complete_coverage_learners)} complete coverage ·{' '}
                        {asNum(row.confirmed_contacts_count)} confirmed ·{' '}
                        {asNum(row.observed_reengagements_count)} re-engaged
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="co-empty-box">
                Select a programme above to view team caseload balance, or switch to Outcomes for cross-programme history.
              </div>
            )}
          </section>
        </div>

        {/* Right Rail: Prioritized Needs Attention Today (Civitas Suggested Actions / Salesforce Today's Tasks style) */}
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">NEEDS ATTENTION TODAY</span>
              <h2>Priority Cohort Investigations</h2>
            </div>
            <span className="co-pill co-pill-neutral">{sortedFindings.length} surfaced</span>
          </div>

          {sortedFindings.length ? (
            <div className="co-attention-list">
              {sortedFindings.map((finding, idx) => {
                const inv = (finding.investigation ?? null) as Data | null
                const expl = (inv?.explanation ?? null) as Data | null
                const fId = typeof finding.finding_id === 'string' ? finding.finding_id : ''
                const fRev = typeof finding.revision === 'number' ? String(finding.revision) : '1'
                const cov = coverageMeta(finding.coverage_status)
                const cohortLabel =
                  typeof finding.cohort_name === 'string' && finding.cohort_name.trim()
                    ? finding.cohort_name
                    : cohortName || programName || 'Programme Scope'
                const unassigned = asNum(finding.without_case_count)
                const openCases = asNum(finding.open_case_count)
                const totalAffected = asNum(finding.visible_affected_count)

                return (
                  <article className="co-attention-card" key={`${fId}-${idx}`}>
                    <div className="co-card-head" style={{ marginBottom: 4 }}>
                      <span className="co-page-eyebrow">{cohortLabel}</span>
                      <StatusPill tone={cov.tone}>{cov.label}</StatusPill>
                    </div>
                    <h4>{String(finding.concern ?? 'Academic support signal')}</h4>
                    <p className="co-attention-stats">
                      <strong>{totalAffected}</strong> affected learner{totalAffected === 1 ? '' : 's'} ·{' '}
                      <strong>{openCases}</strong> in support ·{' '}
                      <strong>{unassigned}</strong> needing review
                    </p>
                    {expl?.summary ? (
                      <p className="co-attention-summary">{String(expl.summary)}</p>
                    ) : (
                      <p className="co-attention-summary">
                        Verified operational pattern computed from latest visible academic records.
                      </p>
                    )}
                    {fId && (
                      <button
                        type="button"
                        className="co-btn-primary"
                        disabled={loading}
                        onClick={() => onOpenFinding(fId, fRev)}
                      >
                        Open Batch Investigation →
                      </button>
                    )}
                  </article>
                )
              })}
            </div>
          ) : (
            <div className="co-empty-box">
              No active batch alerts require review right now.
            </div>
          )}
        </section>
      </div>

      {/* Bottom 3-Card Operational Pulse Strip (Set 01 Customer_Experience.html layout) */}
      <div className="co-pulse-grid">
        <article className="co-pulse-card">
          <div>
            <span className="co-page-eyebrow">TEAM WORKLOAD</span>
            <h3>Due Follow-Ups &amp; Balance</h3>
            <p>
              {capacity
                ? `${dueFollowUps} due follow-up task(s), including ${overdueFollowUps} overdue across ${capacityTeams.length} team(s).`
                : `${openFollowUpsCount} open follow-up task(s) across active cases in scope.`}
            </p>
          </div>
          <div>
            <button
              type="button"
              className="co-btn-secondary"
              onClick={() => onNavigateTab('capacity')}
            >
              Review Assignments →
            </button>
          </div>
        </article>

        <article className="co-pulse-card">
          <div>
            <span className="co-page-eyebrow">OBSERVATION OUTCOMES</span>
            <h3>Post-Support Activity</h3>
            <p>
              {outcomes
                ? `${completeLearnersOut} complete-coverage learners tracked · ${confirmedContacts} confirmed contacts · ${observedReengagements} subsequent re-engagements (observational only).`
                : 'Inspect verified post-intervention delivery, response, and later activity inside declared observation windows.'}
            </p>
          </div>
          <div>
            <button
              type="button"
              className="co-btn-secondary"
              onClick={() => onNavigateTab('outcomes')}
            >
              View Outcomes →
            </button>
          </div>
        </article>

        <article className="co-pulse-card">
          <div>
            <span className="co-page-eyebrow">SOURCE DATA COVERAGE</span>
            <h3>Feed Freshness &amp; Quality</h3>
            <p>
              {healthItems.length > 0
                ? `${freshFeeds} current source connector(s), ${staleOrFailedFeeds} stale or requiring attention across ${completeFindings}/${findings.length} verified findings.`
                : `${completeFindings} of ${findings.length} surfaced finding(s) have Verified Data coverage; ${partialFindings + incompleteFindings} show partial or incomplete feeds.`}
            </p>
          </div>
          <div>
            <button
              type="button"
              className="co-btn-secondary"
              onClick={onNavigateAdminSources}
            >
              View Source Health →
            </button>
          </div>
        </article>
      </div>
    </div>
  )
}
