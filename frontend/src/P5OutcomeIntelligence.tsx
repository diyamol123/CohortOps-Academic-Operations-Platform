import { useCallback, useEffect, useState, type FormEvent } from 'react'

type Data = Record<string, unknown>
type Request = (path: string, options?: RequestInit) => Promise<Data | null>

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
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
      setNotice(`Exported ${countHeader} scoped outcome row(s).`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Outcome CSV export failed.')
    } finally {
      setLoading(false)
    }
  }

  async function handleCreateWindow(event: FormEvent) {
    event.preventDefault()
    if (!institution.trim() || !program.trim()) {
      setError('Select an institution and program to create an observation window.')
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
      setNotice('Observation window created.')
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
      const closed = await request(`/outcome-windows/${show(win.id)}/close`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          expected_revision: Number(win.revision ?? 1),
        }),
      })
      const autoRev = (closed?.auto_triggered_review ?? null) as Data | null
      setNotice(
        autoRev
          ? `Observation window closed and Outcome Review auto-triggered (${show(autoRev.status)}).`
          : 'Observation window closed.',
      )
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to close window.')
    } finally {
      setLoading(false)
    }
  }

  async function handleTriggerReview(win: Data) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const res = await request(`/outcome-windows/${show(win.id)}/review`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
        }),
      })
      const runInfo = (res?.agent_run ?? {}) as Data
      setNotice(
        `Outcome Review ${show(runInfo.status)} (deterministic metrics preserved; causal claims prohibited).`,
      )
      await loadAll()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to trigger outcome review.')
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
      setError(e instanceof Error ? e.message : 'Unable to load lifecycle trail.')
    } finally {
      setLoading(false)
    }
  }

  const crossProgram = asArray(outcomes?.cross_program_summary)
  const inadequateItems = asArray(outcomes?.inadequate_coverage_items)
  const unknownDeliveries = asArray(outcomes?.unknown_deliveries)
  const windows = asArray(outcomes?.observation_windows)

  return (
    <div className="p5-outcomes">
      <section className="p1-panel">
        <div className="p1-heading">
          <div>
            <span className="p1-kicker">P5 · OUTCOME INTELLIGENCE &amp; CROSS-PROGRAM REPORTING</span>
            <h2>Observed Outcomes &amp; Declared Denominators</h2>
          </div>
          <div className="p1-heading-actions">
            <button className="p1-secondary" type="button" disabled={loading || !institution} onClick={() => void loadAll()}>
              Refresh outcomes
            </button>
            <button className="p1-primary" type="button" disabled={loading || !institution} onClick={() => void handleExportCsv()}>
              Export Scoped CSV
            </button>
          </div>
        </div>

        <p className="p1-muted">
          {outcomes?.declared_denominator_rule
            ? show(outcomes.declared_denominator_rule)
            : 'Complete-coverage observations only; partial/incomplete/unknown coverage excluded.'}{' '}
          <strong>Observational only — causal claims prohibited.</strong>
        </p>

        {error && <div className="p1-error" role="alert">{error}</div>}
        {notice && <div className="p1-notice" role="status">{notice}</div>}

        <div className="p1-inline" style={{ marginBottom: 14 }}>
          <label>
            Filter action type
            <input
              value={actionFilter}
              onChange={e => setActionFilter(e.target.value)}
              placeholder="academic_follow_up"
            />
          </label>
          <label>
            Observation window
            <select
              value={selectedWindowId}
              onChange={e => setSelectedWindowId(e.target.value)}
            >
              <option value="">All windows</option>
              {windows.map((w, idx) => (
                <option key={idx} value={String(w.id ?? '')}>
                  {show(w.title)} ({show(w.status)})
                </option>
              ))}
            </select>
          </label>
          <label className="p1-check">
            <input
              type="checkbox"
              checked={includeInadequate}
              onChange={e => setIncludeInadequate(e.target.checked)}
            />
            Show excluded inadequate-coverage rows in drill-down
          </label>
          <button
            className="p1-secondary"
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
            Apply filter
          </button>
        </div>

        {outcomes && (
          <div className="p1-metrics">
            <div className="p1-metric">
              <span>Complete-Coverage Learners</span>
              <strong>{show(outcomes.complete_coverage_learners)}</strong>
            </div>
            <div className="p1-metric">
              <span>Attempted Contacts</span>
              <strong>{show(outcomes.attempted_contacts_count)}</strong>
            </div>
            <div className="p1-metric">
              <span>Confirmed Contacts (Delivered)</span>
              <strong>{show(outcomes.confirmed_contacts_count)}</strong>
            </div>
            <div className="p1-metric">
              <span>Unknown Deliveries (Held)</span>
              <strong>{show(outcomes.unknown_deliveries_count)}</strong>
            </div>
            <div className="p1-metric">
              <span>Responses Recorded</span>
              <strong>{show(outcomes.response_count)}</strong>
            </div>
            <div className="p1-metric">
              <span>Observed Re-Engagements</span>
              <strong>{show(outcomes.observed_reengagements_count)}</strong>
            </div>
            <div className="p1-metric">
              <span>Inadequate Coverage (Excluded)</span>
              <strong>{show(outcomes.inadequate_coverage_count)}</strong>
            </div>
          </div>
        )}

        <h3>Cross-Program Summary</h3>
        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Program</th>
                <th>Complete Learners</th>
                <th>Confirmed Contacts</th>
                <th>Unknown Delivery</th>
                <th>Responses</th>
                <th>Observed Re-Engagements</th>
                <th>Excluded Coverage</th>
                <th>Reach Rate</th>
                <th>Observed Rate</th>
              </tr>
            </thead>
            <tbody>
              {crossProgram.length ? (
                crossProgram.map((row, idx) => (
                  <tr key={idx}>
                    <td>{show(row.program_name)}</td>
                    <td>{show(row.complete_coverage_learners)}</td>
                    <td>{show(row.confirmed_contacts_count)}</td>
                    <td>{show(row.unknown_deliveries_count)}</td>
                    <td>{show(row.response_count)}</td>
                    <td>{show(row.observed_reengagements_count)}</td>
                    <td>{show(row.inadequate_coverage_count)}</td>
                    <td>{show(row.reach_rate)}</td>
                    <td>{show(row.observed_reengagement_rate)}</td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan={9}>No cross-program outcomes available in current scope.</td></tr>
              )}
            </tbody>
          </table>
        </div>

        {(inadequateItems.length > 0 || unknownDeliveries.length > 0) && (
          <div className="p1-two" style={{ marginTop: 16 }}>
            <article className="p3-card">
              <h4>Excluded Inadequate-Coverage Bucket ({inadequateItems.length})</h4>
              <p className="p1-muted">Excluded from complete-coverage denominators and rates.</p>
              <div className="p1-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Observation</th>
                      <th>Coverage</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {inadequateItems.slice(0, 15).map((item, idx) => (
                      <tr key={idx}>
                        <td>{show(item.observation_id)}</td>
                        <td><span className="p3-badge warn">{show(item.coverage_status)}</span></td>
                        <td>{show(item.exclusion_reason)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>

            <article className="p3-card">
              <h4>Unresolved Unknown Deliveries ({unknownDeliveries.length})</h4>
              <p className="p1-muted">Held separately from confirmed and failed counts until reconciled.</p>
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
                    {unknownDeliveries.slice(0, 15).map((item, idx) => (
                      <tr key={idx}>
                        <td>{show(item.intervention_id)}</td>
                        <td>{show(item.case_id)}</td>
                        <td>{show(item.provider_correlation_id)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          </div>
        )}
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">OBSERVATION WINDOWS &amp; OUTCOME REVIEW</span>
        <h2>Observation Windows &amp; Bounded AI Summary</h2>

        <form className="p1-inline" onSubmit={e => void handleCreateWindow(e)}>
          <label>
            Window title
            <input required value={windowTitle} onChange={e => setWindowTitle(e.target.value)} />
          </label>
          <label>
            Start (ISO optional)
            <input value={windowStart} onChange={e => setWindowStart(e.target.value)} placeholder="default: 14d ago" />
          </label>
          <label>
            End (ISO optional)
            <input value={windowEnd} onChange={e => setWindowEnd(e.target.value)} placeholder="default: now" />
          </label>
          <button className="p1-primary" disabled={loading || !program}>Create window</button>
        </form>

        <div className="p1-table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Title</th>
                <th>Status</th>
                <th>Rev</th>
                <th>Window</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {windows.length ? (
                windows.map((w, idx) => (
                  <tr key={idx}>
                    <td>{show(w.title)}</td>
                    <td><span className={`p3-badge ${w.status === 'reviewed' ? 'ok' : 'warn'}`}>{show(w.status)}</span></td>
                    <td>{show(w.revision)}</td>
                    <td>{show(w.window_start)} → {show(w.window_end)}</td>
                    <td>
                      <div className="p1-actions">
                        {w.status === 'open' && (
                          <button className="p1-secondary" type="button" disabled={loading} onClick={() => void handleCloseWindow(w)}>
                            Close window
                          </button>
                        )}
                        {(w.status === 'closed' || w.status === 'reviewed') && (
                          <button className="p1-primary" type="button" disabled={loading} onClick={() => void handleTriggerReview(w)}>
                            Trigger Outcome Review
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan={5}>No observation windows created yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>

        {reviews.length > 0 && (
          <div className="p3-grid" style={{ marginTop: 14 }}>
            {reviews.map((rev, idx) => (
              <article className="p3-card" key={idx}>
                <div className="p1-heading">
                  <h4>Outcome Review · {show(rev.id)}</h4>
                  <span className={`p3-badge ${rev.status === 'validated' ? 'ok' : 'warn'}`}>{show(rev.status)}</span>
                </div>
                <p className="p1-muted">Window: {show(rev.window_id)} · rev {show(rev.window_revision)}</p>
                {rev.explanation ? (
                  <pre className="p1-json">{show(rev.explanation)}</pre>
                ) : (
                  <p className="p1-muted">AI disabled or in deterministic fallback — quantitative metrics preserved.</p>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">EVIDENCE DRILL-DOWN &amp; CONNECTED TRAIL</span>
        <h2>Observation Drill-Down ({drilldown.length})</h2>
        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Program / Cohort</th>
                <th>Intervention</th>
                <th>Delivery</th>
                <th>Coverage</th>
                <th>Denominator</th>
                <th>Re-engaged</th>
                <th>Trail</th>
              </tr>
            </thead>
            <tbody>
              {drilldown.length ? (
                drilldown.slice(0, 40).map((row, idx) => (
                  <tr key={idx}>
                    <td>{show(row.program_name)} · {show(row.cohort_name)}</td>
                    <td>{show(row.intervention_type)}</td>
                    <td>{show(row.delivery_status)}</td>
                    <td>
                      <span className={`p3-badge ${row.included_in_complete_denominator ? 'ok' : 'warn'}`}>
                        {show(row.coverage_status)}
                      </span>
                    </td>
                    <td>{row.included_in_complete_denominator ? 'Included' : 'Excluded'}</td>
                    <td>{show(row.observed_reengagement)}</td>
                    <td>
                      <button
                        className="p1-secondary"
                        type="button"
                        disabled={loading || !row.enrollment_id}
                        onClick={() => void loadTrail(String(row.enrollment_id))}
                      >
                        Inspect trail
                      </button>
                    </td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan={7}>No outcome observations found in current scope.</td></tr>
              )}
            </tbody>
          </table>
        </div>

        {trail && (
          <div className="p3-card" style={{ marginTop: 14 }}>
            <div className="p1-heading">
              <div>
                <span className="p1-kicker">CONNECTED END-TO-END AUDIT TRAIL</span>
                <h3>Enrollment {show((trail.enrollment as Data | undefined)?.id)}</h3>
              </div>
              <button className="p1-secondary" type="button" onClick={() => setTrail(null)}>
                Close trail
              </button>
            </div>
            <p className="p1-muted">
              Findings: {asArray(trail.findings).length} · Approvals: {asArray(trail.approvals).length} ·
              Commands: {asArray(trail.commands).length} · Interventions: {asArray(trail.interventions).length} ·
              Observations: {asArray(trail.outcome_observations).length} · Learning Activity Revisions: {asArray(trail.learning_activity).length}
            </p>
            <pre className="p1-json">{JSON.stringify(trail, null, 2)}</pre>
          </div>
        )}
      </section>
    </div>
  )
}
