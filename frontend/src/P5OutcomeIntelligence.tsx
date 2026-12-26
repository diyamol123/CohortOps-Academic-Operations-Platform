import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { formatDateTime, formatShortDate, humanizeCode, shortHandle } from './ui/enterpriseModel'

type Data = Record<string, unknown>
type Request = (path: string, options?: RequestInit) => Promise<Data | null>

const ACTION_FILTER_OPTIONS = [
  { value: '', label: 'All Support Actions' },
  { value: 'academic_follow_up', label: 'Academic Follow-Up' },
  { value: 'missed_milestone_check_in', label: 'Missed Milestone Check-In' },
  { value: 'counselor_assignment_check_in', label: 'Counselor Assignment Check-In' },
]

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function asNum(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0
}

function formatPct(rate: unknown): string {
  if (typeof rate !== 'number' || !Number.isFinite(rate)) return '0.0%'
  return `${(rate * 100).toFixed(1)}%`
}

function formatExclusionReason(status: unknown, raw: unknown): string {
  const cov = String(status ?? '')
  if (cov === 'partial') return 'Partial activity feed excluded from rate denominator'
  if (cov === 'incomplete') return 'Incomplete activity feed excluded from rate denominator'
  if (cov === 'unknown') return 'Unverified coverage status excluded from rate denominator'
  return humanizeCode(raw)
}

function windowStatusBadge(status: unknown): { label: string; cls: string } {
  const s = String(status ?? '')
  if (s === 'reviewed') return { label: 'Reviewed', cls: 'co-pill-ok' }
  if (s === 'closed') return { label: 'Closed — Ready for Review', cls: 'co-pill-info' }
  if (s === 'open') return { label: 'Collecting Activity', cls: 'co-pill-warn' }
  return { label: humanizeCode(s), cls: 'co-pill-neutral' }
}

function reviewSummaryContent(explanation: unknown): { summary: string; reasons: string[]; note: string } {
  if (!explanation || typeof explanation !== 'object') {
    return {
      summary: typeof explanation === 'string' ? explanation : '',
      reasons: [],
      note: '',
    }
  }
  const obj = explanation as Data
  return {
    summary: typeof obj.summary === 'string' ? obj.summary : '',
    reasons: Array.isArray(obj.reasons) ? obj.reasons.map(String) : [],
    note:
      typeof obj.confidence_note === 'string'
        ? obj.confidence_note
        : typeof obj.disclaimer === 'string'
          ? obj.disclaimer
          : '',
  }
}

export default function P5OutcomeIntelligence({
  institution,
  program,
  cohort,
  request,
  getToken,
}: {
  institution: string
  program: string
  cohort: string
  request: Request
  getToken: () => Promise<string>
}) {
  const [outcomes, setOutcomes] = useState<Data | null>(null)
  const [drilldown, setDrilldown] = useState<Data[]>([])
  const [reviews, setReviews] = useState<Data[]>([])
  const [trail, setTrail] = useState<Data | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [actionFilter, setActionFilter] = useState('')
  const [appliedAction, setAppliedAction] = useState('')
  const [selectedWindowId, setSelectedWindowId] = useState('')
  const [includeInadequate, setIncludeInadequate] = useState(true)

  const [windowTitle, setWindowTitle] = useState('Post-Outreach Observation Window')
  const [windowStart, setWindowStart] = useState('')
  const [windowEnd, setWindowEnd] = useState('')

  function queryParams(extra: Record<string, string> = {}) {
    const params = new URLSearchParams({ institution_id: institution.trim() })
    if (program.trim()) params.set('program_id', program.trim())
    if (cohort.trim()) params.set('cohort_id', cohort.trim())
    if (appliedAction.trim()) params.set('action', appliedAction.trim())
    const activeWindow = asArray(outcomes?.observation_windows).find(
      w => String(w.id ?? '') === selectedWindowId,
    )
    if (activeWindow) {
      if (activeWindow.window_start) params.set('window_start', String(activeWindow.window_start))
      if (activeWindow.window_end) params.set('window_end', String(activeWindow.window_end))
    }
    Object.entries(extra).forEach(([k, v]) => params.set(k, v))
    return `?${params}`
  }

  const loadAll = useCallback(async () => {
    if (!institution.trim()) return
    setLoading(true)
    setError('')
    try {
      const [outRes, drillRes, revRes] = await Promise.all([
        request(`/outcomes${queryParams()}`),
        request(
          `/outcomes/drilldown${queryParams({
            include_inadequate: String(includeInadequate),
          })}`,
        ),
        request(`/outcomes/reviews${queryParams()}`),
      ])
      setOutcomes(outRes)
      setDrilldown(asArray(drillRes?.items))
      setReviews(asArray(revRes?.items))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load outcome intelligence.')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [institution, program, cohort, appliedAction, selectedWindowId, includeInadequate, request])

  useEffect(() => {
    if (institution.trim()) {
      void loadAll()
    }
  }, [institution, program, cohort, appliedAction, selectedWindowId, includeInadequate, loadAll])

  async function handleExportCsv() {
    if (!institution.trim()) return
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const token = await getToken()
      const res = await fetch(
        `/api/v1/outcomes/export${queryParams({
          format: 'csv',
          include_inadequate: String(includeInadequate),
        })}`,
        {
          headers: {
            Authorization: `Bearer ${token}`,
            'X-Request-ID': crypto.randomUUID(),
          },
        },
      )
      if (!res.ok) {
        const text = await res.text()
        throw new Error(text || `Export failed (${res.status})`)
      }
      const csvText = await res.text()
      const countHeader = res.headers.get('X-Export-Count') ?? '0'
      const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = 'cohortops-outcomes-export.csv'
      anchor.click()
      URL.revokeObjectURL(url)
      setNotice(`Exported ${countHeader} scoped outcome record(s) to CSV.`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Outcome CSV export failed.')
    } finally {
      setLoading(false)
    }
  }

  async function handleCreateWindow(event: FormEvent) {
    event.preventDefault()
    if (!institution.trim() || !program.trim()) {
      setError('Select a specific Programme in the scope bar before creating an observation window.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const now = new Date()
      const weekAgo = new Date(now.getTime() - 14 * 86400 * 1000)
      await request('/outcome-windows', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          program_id: program,
          cohort_id: cohort || null,
          title: windowTitle.trim(),
          qualifying_activity_definition: {
            min_attendance_rate: 75,
            event_kinds: ['attendance', 'submission'],
          },
          window_start: windowStart ? new Date(windowStart).toISOString() : weekAgo.toISOString(),
          window_end: windowEnd ? new Date(windowEnd).toISOString() : now.toISOString(),
        }),
      })
      setNotice('Observation window created and tracking qualifying learner activity.')
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to create observation window.')
    } finally {
      setLoading(false)
    }
  }

  async function handleCloseWindow(win: Data) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const closed = await request(`/outcome-windows/${String(win.id ?? '')}/close`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          expected_revision: Number(win.revision ?? 1),
        }),
      })
      const autoRev = (closed?.auto_triggered_review ?? null) as Data | null
      setNotice(
        autoRev
          ? `Observation window closed and bounded Outcome Review initiated (${humanizeCode(autoRev.status)}).`
          : 'Observation window closed cleanly.',
      )
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to close observation window.')
    } finally {
      setLoading(false)
    }
  }

  async function handleTriggerReview(win: Data) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const res = await request(`/outcome-windows/${String(win.id ?? '')}/review`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
        }),
      })
      const runInfo = (res?.agent_run ?? {}) as Data
      setNotice(
        `Outcome Review ${humanizeCode(runInfo.status ?? 'queued')} — quantitative denominators remain deterministic and non-causal.`,
      )
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to trigger Outcome Review.')
    } finally {
      setLoading(false)
    }
  }

  async function loadTrail(enrollmentId: string) {
    setLoading(true)
    setError('')
    try {
      const res = await request(
        `/outcomes/trail?institution_id=${encodeURIComponent(institution)}&enrollment_id=${encodeURIComponent(enrollmentId)}`,
      )
      setTrail(res)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load connected lifecycle trail.')
    } finally {
      setLoading(false)
    }
  }

  const crossProgram = asArray(outcomes?.cross_program_summary)
  const inadequateItems = asArray(outcomes?.inadequate_coverage_items)
  const unknownDeliveries = asArray(outcomes?.unknown_deliveries)
  const windows = asArray(outcomes?.observation_windows)

  const completeLearners = asNum(outcomes?.complete_coverage_learners)
  const attemptedContacts = asNum(outcomes?.attempted_contacts_count)
  const confirmedContacts = asNum(outcomes?.confirmed_contacts_count)
  const unknownCount = asNum(outcomes?.unknown_deliveries_count)
  const responseCount = asNum(outcomes?.response_count)
  const reengagedCount = asNum(outcomes?.observed_reengagements_count)
  const inadequateCount = asNum(outcomes?.inadequate_coverage_count)

  const stageBaselineMax = Math.max(1, completeLearners, attemptedContacts, confirmedContacts, responseCount, reengagedCount)

  return (
    <div className="co-stack">
      <div className="co-page-header">
        <div>
          <span className="co-page-eyebrow">OUTCOME INTELLIGENCE &amp; IMPACT MEASUREMENT</span>
          <h1 className="co-page-title">Outcomes &amp; Impact</h1>
          <p className="co-page-subtitle">
            Track outreach reach, observed re-engagement, data coverage exclusions, and connected learner support journeys across programmes.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            className="co-btn-secondary"
            type="button"
            disabled={loading || !institution}
            onClick={() => void loadAll()}
          >
            Refresh Outcomes
          </button>
          <button
            className="co-btn-primary"
            type="button"
            disabled={loading || !institution}
            onClick={() => void handleExportCsv()}
          >
            Export Scoped CSV
          </button>
        </div>
      </div>

      {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
      {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

      <div className="co-banner co-banner-info">
        <span>
          <strong>Declared Denominator &amp; Non-Causal Safeguard:</strong> Only complete activity-feed observations enter rate denominators. Partial, incomplete, and ambiguous delivery records are separated below. Observed figures never assert causal attribution.
        </span>
      </div>

      {/* Filters Bar */}
      <section className="co-card" style={{ padding: 16 }}>
        <div className="co-action-strip" style={{ marginBottom: 0 }}>
          <label className="co-field-inline" style={{ minWidth: 220 }}>
            <span>Support Action Filter</span>
            <select value={actionFilter} onChange={e => setActionFilter(e.target.value)}>
              {ACTION_FILTER_OPTIONS.map(opt => (
                <option key={opt.value || 'all'} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>

          <label className="co-field-inline" style={{ minWidth: 240, flex: '1 1 240px' }}>
            <span>Observation Window</span>
            <select value={selectedWindowId} onChange={e => setSelectedWindowId(e.target.value)}>
              <option value="">All observation windows</option>
              {windows.map((w, idx) => (
                <option key={idx} value={String(w.id ?? '')}>
                  {String(w.title ?? 'Window')} ({windowStatusBadge(w.status).label})
                </option>
              ))}
            </select>
          </label>

          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--co-ink-secondary)', padding: '8px 4px' }}>
            <input
              type="checkbox"
              checked={includeInadequate}
              onChange={e => setIncludeInadequate(e.target.checked)}
            />
            Show excluded low-coverage rows in audit drill-down
          </label>

          <button
            className="co-btn-secondary"
            type="button"
            disabled={loading}
            onClick={() => {
              if (appliedAction === actionFilter.trim()) {
                void loadAll()
              } else {
                setAppliedAction(actionFilter.trim())
              }
            }}
          >
            Apply Filters
          </button>
        </div>
      </section>

      {/* Top 4 Headline Metrics */}
      <div className="co-kpi-grid">
        <div className="co-kpi-card">
          <span className="co-kpi-label">Verified-Coverage Learners</span>
          <strong className="co-kpi-value">{outcomes ? completeLearners : '—'}</strong>
          <span className="co-kpi-foot">Complete feed baseline denominator</span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Confirmed Outreach Contacts</span>
          <strong className="co-kpi-value">{outcomes ? confirmedContacts : '—'}</strong>
          <span className="co-kpi-foot">
            {outcomes ? `Reach rate: ${formatPct(outcomes.reach_rate)} · ${attemptedContacts} attempted` : 'Delivered vs complete baseline'}
          </span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Responses Recorded</span>
          <strong className="co-kpi-value">{outcomes ? responseCount : '—'}</strong>
          <span className="co-kpi-foot">Learner replies logged post-outreach</span>
        </div>
        <div className="co-kpi-card">
          <span className="co-kpi-label">Observed Re-Engagements</span>
          <strong className="co-kpi-value" style={reengagedCount > 0 ? { color: 'var(--co-ok-ink)' } : undefined}>
            {outcomes ? reengagedCount : '—'}
          </strong>
          <span className="co-kpi-foot">
            {outcomes ? `Observed rate: ${formatPct(outcomes.observed_reengagement_rate)} (non-causal)` : 'Qualifying post-support activity'}
          </span>
        </div>
      </div>

      {/* Non-Funnel Stage Comparison + Coverage Integrity Exclusions */}
      <div className="co-sub-two">
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">INDEPENDENT STAGE METRICS (NON-FUNNEL)</span>
              <h2>Declared Populations &amp; Support Reach</h2>
            </div>
            <span className="co-pill co-pill-neutral">Denominator-Bound</span>
          </div>
          <p style={{ marginTop: 0, marginBottom: 14, fontSize: 12, color: 'var(--co-ink-muted)' }}>
            Each bar shows its own verified population count rather than a cascading conversion funnel, preventing distorted progression assumptions when feed coverage varies.
          </p>

          <div className="co-bar-list">
            {[
              {
                label: 'Verified-Coverage Baseline Learners',
                value: completeLearners,
                meta: 'Denominator population',
                cls: 'co-bar-fill-slate',
              },
              {
                label: 'Attempted Outreach Contacts',
                value: attemptedContacts,
                meta: 'Dispatched attempts in scope',
                cls: 'co-bar-fill-teal',
              },
              {
                label: 'Confirmed Contacts (Delivered)',
                value: confirmedContacts,
                meta: `Reach rate: ${formatPct(outcomes?.reach_rate)}`,
                cls: 'co-bar-fill-teal',
              },
              {
                label: 'Learner Responses Recorded',
                value: responseCount,
                meta: 'Replies recorded',
                cls: 'co-bar-fill-amber',
              },
              {
                label: 'Observed Re-Engagements',
                value: reengagedCount,
                meta: `Observed rate: ${formatPct(outcomes?.observed_reengagement_rate)}`,
                cls: 'co-bar-fill-teal',
              },
            ].map(stage => {
              const widthPct = stage.value > 0 ? Math.max(6, Math.round((stage.value / stageBaselineMax) * 100)) : 0
              return (
                <div key={stage.label} className="co-bar-item">
                  <div className="co-bar-meta">
                    <strong>{stage.label}</strong>
                    <span>
                      <strong>{stage.value}</strong> · {stage.meta}
                    </span>
                  </div>
                  <div className="co-bar-track">
                    <div className={stage.cls} style={{ width: `${widthPct}%` }} />
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">DATA INTEGRITY &amp; HELD RECORDS</span>
              <h2>Exclusions &amp; Pending Confirmations</h2>
            </div>
            <span className={`co-pill ${(unknownCount + inadequateCount) > 0 ? 'co-pill-warn' : 'co-pill-ok'}`}>
              {(unknownCount + inadequateCount) > 0 ? `${unknownCount + inadequateCount} Held Outside Rates` : 'Zero Exclusions'}
            </span>
          </div>

          <div className="co-spotlight-grid">
            <div className="co-spotlight-tile">
              <span>Ambiguous Deliveries (Held)</span>
              <strong style={unknownCount > 0 ? { color: 'var(--co-warn-ink)' } : undefined}>{unknownCount}</strong>
              <span style={{ marginTop: 4 }}>Separated until provider confirmation completes</span>
            </div>
            <div className="co-spotlight-tile">
              <span>Inadequate Feed Coverage (Excluded)</span>
              <strong style={inadequateCount > 0 ? { color: 'var(--co-warn-ink)' } : undefined}>{inadequateCount}</strong>
              <span style={{ marginTop: 4 }}>Partial/incomplete feeds kept outside denominators</span>
            </div>
          </div>

          {inadequateItems.length > 0 && (
            <div className="p1-table-wrap" style={{ marginBottom: 12 }}>
              <table>
                <thead>
                  <tr>
                    <th>Observation</th>
                    <th>Coverage</th>
                    <th>Exclusion Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {inadequateItems.slice(0, 10).map((item, idx) => (
                    <tr key={idx}>
                      <td className="co-handle">{shortHandle(item.observation_id, 'OBS')}</td>
                      <td><span className="co-pill co-pill-warn">{humanizeCode(item.coverage_status)}</span></td>
                      <td>{formatExclusionReason(item.coverage_status, item.exclusion_reason)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {unknownDeliveries.length > 0 && (
            <div className="p1-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Intervention</th>
                    <th>Case</th>
                    <th>Correlation</th>
                  </tr>
                </thead>
                <tbody>
                  {unknownDeliveries.slice(0, 10).map((item, idx) => (
                    <tr key={idx}>
                      <td className="co-handle">{shortHandle(item.intervention_id, 'INT')}</td>
                      <td className="co-handle">{shortHandle(item.case_id, 'CASE')}</td>
                      <td className="co-handle">{String(item.provider_correlation_id ?? '—')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {inadequateItems.length === 0 && unknownDeliveries.length === 0 && (
            <div className="co-empty-box">
              No excluded low-coverage observations or held ambiguous deliveries recorded in this scope.
            </div>
          )}
        </section>
      </div>

      {/* Cross-Programme Comparison Table */}
      <section className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">CROSS-PROGRAMME BENCHMARK</span>
            <h2>Programme Outcomes Summary ({crossProgram.length})</h2>
          </div>
          <span className="co-pill co-pill-neutral">Declared Coverage Denominators</span>
        </div>

        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Programme</th>
                <th>Baseline Learners</th>
                <th>Confirmed Delivered</th>
                <th>Held Unknown</th>
                <th>Responses</th>
                <th>Observed Re-Engaged</th>
                <th>Excluded Coverage</th>
                <th>Reach Rate</th>
                <th>Observed Rate</th>
              </tr>
            </thead>
            <tbody>
              {crossProgram.length ? (
                crossProgram.map((row, idx) => (
                  <tr key={idx}>
                    <td><strong>{String(row.program_name ?? '—')}</strong></td>
                    <td>{String(row.complete_coverage_learners ?? 0)}</td>
                    <td>{String(row.confirmed_contacts_count ?? 0)}</td>
                    <td>{String(row.unknown_deliveries_count ?? 0)}</td>
                    <td>{String(row.response_count ?? 0)}</td>
                    <td>{String(row.observed_reengagements_count ?? 0)}</td>
                    <td>{String(row.inadequate_coverage_count ?? 0)}</td>
                    <td><span className="co-pill co-pill-info">{formatPct(row.reach_rate)}</span></td>
                    <td><span className="co-pill co-pill-ok">{formatPct(row.observed_reengagement_rate)}</span></td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={9}>
                    No cross-programme outcome observations recorded in this scope yet. Create or close an observation window below once support outreach has been delivered.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Observation Windows & Bounded Outcome Review */}
      <section className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">OBSERVATION WINDOWS &amp; EXECUTIVE BRIEFING</span>
            <h2>Observation Windows &amp; Outcome Reviews ({windows.length})</h2>
          </div>
          <span className="co-pill co-pill-neutral">Automated Summary on Window Close</span>
        </div>

        <form onSubmit={e => void handleCreateWindow(e)}>
          <div className="co-action-strip">
            <label className="co-field-inline" style={{ flex: '1 1 250px' }}>
              <span>Window Title</span>
              <input
                required
                value={windowTitle}
                onChange={e => setWindowTitle(e.target.value)}
                placeholder="Post-Outreach Observation Window"
              />
            </label>
            <label className="co-field-inline" style={{ minWidth: 185 }}>
              <span>Start Date (optional)</span>
              <input
                type="date"
                value={windowStart}
                onChange={e => setWindowStart(e.target.value)}
              />
            </label>
            <label className="co-field-inline" style={{ minWidth: 185 }}>
              <span>End Date (optional)</span>
              <input
                type="date"
                value={windowEnd}
                onChange={e => setWindowEnd(e.target.value)}
              />
            </label>
            <button className="co-btn-primary" type="submit" disabled={loading || !program}>
              + Create Observation Window
            </button>
          </div>
        </form>

        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Observation Window</th>
                <th>Status</th>
                <th>Revision</th>
                <th>Date Range</th>
                <th>Workflow Action</th>
              </tr>
            </thead>
            <tbody>
              {windows.length ? (
                windows.map((w, idx) => {
                  const st = windowStatusBadge(w.status)
                  return (
                    <tr key={idx}>
                      <td><strong>{String(w.title ?? 'Observation Window')}</strong></td>
                      <td><span className={`co-pill ${st.cls}`}>{st.label}</span></td>
                      <td>Rev #{String(w.revision ?? 1)}</td>
                      <td>{formatShortDate(w.window_start)} → {formatShortDate(w.window_end)}</td>
                      <td>
                        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                          {w.status === 'open' && (
                            <button
                              className="co-btn-secondary"
                              type="button"
                              disabled={loading}
                              onClick={() => void handleCloseWindow(w)}
                            >
                              Close Window
                            </button>
                          )}
                          {(w.status === 'closed' || w.status === 'reviewed') && (
                            <button
                              className="co-btn-primary"
                              type="button"
                              disabled={loading}
                              onClick={() => void handleTriggerReview(w)}
                            >
                              Run Outcome Review
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })
              ) : (
                <tr>
                  <td colSpan={5}>
                    No observation windows created in this scope yet. Specify a post-outreach date range above to evaluate qualifying learner re-engagement.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {reviews.length > 0 && (
          <div className="co-stack" style={{ marginTop: 16 }}>
            {reviews.map((rev, idx) => {
              const parsed = reviewSummaryContent(rev.explanation)
              return (
                <article className="co-attention-card" key={idx}>
                  <div className="co-card-head" style={{ marginBottom: 8 }}>
                    <div>
                      <span className="co-page-eyebrow">BOUNDED OUTCOME SUMMARY · WINDOW REV #{String(rev.window_revision ?? 1)}</span>
                      <h4>Review {shortHandle(rev.id, 'REV')}</h4>
                    </div>
                    <span className={`co-pill ${rev.status === 'validated' || rev.status === 'completed' ? 'co-pill-ok' : 'co-pill-warn'}`}>
                      {humanizeCode(rev.status)}
                    </span>
                  </div>
                  {parsed.summary ? (
                    <>
                      <p style={{ margin: '0 0 8px', fontSize: 13, color: 'var(--co-ink)' }}>{parsed.summary}</p>
                      {parsed.reasons.length > 0 && (
                        <ul style={{ margin: '0 0 8px', paddingLeft: 18, fontSize: 12, color: 'var(--co-ink-secondary)' }}>
                          {parsed.reasons.map((r, rIdx) => (
                            <li key={rIdx}>{r}</li>
                          ))}
                        </ul>
                      )}
                      {parsed.note && (
                        <p style={{ margin: 0, fontSize: 11, color: 'var(--co-ink-muted)' }}>{parsed.note}</p>
                      )}
                    </>
                  ) : (
                    <p style={{ margin: 0, fontSize: 12, color: 'var(--co-ink-muted)' }}>
                      Quantitative metrics preserved deterministically (AI narrative fallback active; causal claims omitted).
                    </p>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>

      {/* Drill-Down & Interactive 6-Stage Connected Support Trail */}
      <section className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">END-TO-END TRACEABILITY</span>
            <h2>Observation Drill-Down &amp; Connected Lifecycle Trail ({drilldown.length})</h2>
          </div>
          <span className="co-pill co-pill-neutral">Finding → Support → Outcome</span>
        </div>

        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Programme / Cohort</th>
                <th>Intervention</th>
                <th>Delivery Status</th>
                <th>Coverage Feed</th>
                <th>Rate Denominator</th>
                <th>Observed Re-Engagement</th>
                <th>Connected Story</th>
              </tr>
            </thead>
            <tbody>
              {drilldown.length ? (
                drilldown.slice(0, 40).map((row, idx) => (
                  <tr key={idx}>
                    <td>
                      <strong>{String(row.program_name ?? '—')}</strong>
                      <div style={{ fontSize: 11, color: 'var(--co-ink-muted)' }}>{String(row.cohort_name ?? '—')}</div>
                    </td>
                    <td>{humanizeCode(row.intervention_type)}</td>
                    <td><span className="co-pill co-pill-neutral">{humanizeCode(row.delivery_status)}</span></td>
                    <td>
                      <span className={`co-pill ${row.included_in_complete_denominator ? 'co-pill-ok' : 'co-pill-warn'}`}>
                        {row.coverage_status === 'complete' ? 'Verified Coverage' : humanizeCode(row.coverage_status)}
                      </span>
                    </td>
                    <td>{row.included_in_complete_denominator ? 'Included' : 'Excluded'}</td>
                    <td>
                      <span className={`co-pill ${row.observed_reengagement ? 'co-pill-ok' : 'co-pill-neutral'}`}>
                        {row.observed_reengagement ? 'Re-Engaged' : 'Not Observed'}
                      </span>
                    </td>
                    <td>
                      <button
                        className="co-btn-secondary"
                        type="button"
                        disabled={loading || !row.enrollment_id}
                        onClick={() => void loadTrail(String(row.enrollment_id))}
                      >
                        Inspect Lifecycle →
                      </button>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7}>No outcome observations recorded in current scope yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {trail && (
          <div className="co-attention-card" style={{ marginTop: 16 }}>
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">CONNECTED SUPPORT LIFECYCLE</span>
                <h3>Enrolment {shortHandle((trail.enrollment as Data | undefined)?.id, 'ENR')}</h3>
              </div>
              <button className="co-btn-secondary" type="button" onClick={() => setTrail(null)}>
                Close Trail
              </button>
            </div>

            <div className="co-kpi-grid" style={{ marginBottom: 12 }}>
              <div className="co-mini-stat">
                <span>1. Early Alerts</span>
                <strong>{asArray(trail.findings).length}</strong>
              </div>
              <div className="co-mini-stat">
                <span>2. Approvals</span>
                <strong>{asArray(trail.approvals).length}</strong>
              </div>
              <div className="co-mini-stat">
                <span>3. Commands</span>
                <strong>{asArray(trail.commands).length}</strong>
              </div>
              <div className="co-mini-stat">
                <span>4. Interventions</span>
                <strong>{asArray(trail.interventions).length}</strong>
              </div>
              <div className="co-mini-stat">
                <span>5. Observations</span>
                <strong>{asArray(trail.outcome_observations).length}</strong>
              </div>
              <div className="co-mini-stat">
                <span>6. Activity Events</span>
                <strong>{asArray(trail.learning_activity).length}</strong>
              </div>
            </div>

            <ul className="co-timeline-list">
              {asArray(trail.approvals).map((app, i) => (
                <li className="co-timeline-item" key={`app-${i}`}>
                  <time>{formatDateTime(app.approved_at)}</time>
                  <strong>Human Approval · Proposal Rev #{String(app.proposal_revision ?? 1)}</strong>
                  <span>Proposal {shortHandle(app.proposal_id, 'PROP')} approved prior to execution</span>
                </li>
              ))}
              {asArray(trail.interventions).map((iv, i) => (
                <li className="co-timeline-item" key={`iv-${i}`}>
                  <time>{formatDateTime(iv.delivered_at ?? iv.created_at)}</time>
                  <strong>Outreach {humanizeCode(iv.intervention_type)}</strong>
                  <span>Consent: {humanizeCode(iv.consent_status)} · Delivery: {humanizeCode(iv.delivery_status)}</span>
                </li>
              ))}
              {asArray(trail.outcome_observations).map((obs, i) => (
                <li className="co-timeline-item" key={`obs-${i}`}>
                  <time>{formatDateTime(obs.observed_at)}</time>
                  <strong>Outcome Observation ({obs.coverage_status === 'complete' ? 'Verified Coverage' : humanizeCode(obs.coverage_status)})</strong>
                  <span>
                    Qualifying events: {String(obs.qualifying_event_count ?? 0)} / {String(obs.eligible_event_count ?? 0)} ·{' '}
                    Re-engaged: {obs.observed_reengagement ? 'Yes' : 'No'}
                  </span>
                </li>
              ))}
              {asArray(trail.learning_activity).slice(0, 6).map((act, i) => (
                <li className="co-timeline-item" key={`act-${i}`}>
                  <time>{formatDateTime(act.occurred_at)}</time>
                  <strong>{humanizeCode(act.kind)} · Rev #{String(act.revision ?? 1)}</strong>
                  <span>
                    Attendance: {act.attendance_rate !== null && act.attendance_rate !== undefined ? `${act.attendance_rate}%` : '—'} · Missed submissions: {String(act.missed_submissions ?? 0)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  )
}
