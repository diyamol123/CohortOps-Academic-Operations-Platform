import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { getFreshAccessToken, initializeKeycloak, keycloak, logoutKeycloak } from './keycloak'
import './P1Workspace.css'
import P2Monitoring from './P2Monitoring'
import P3AdminConfiguration from './P3AdminConfiguration'

type Tab =
  | 'operations'
  | 'learners'
  | 'findings'
  | 'cases'
  | 'outcomes'
  | 'agent_runs'
  | 'monitoring'
  | 'admin'
type Data = Record<string, unknown>
type ScopeCohort = { id: string; name: string; academic_year: string }
type ScopeProgram = { id: string; name: string; cohorts: ScopeCohort[] }
type ScopeInstitution = { id: string; name: string; programs: ScopeProgram[] }

const tabs: { id: Tab; label: string }[] = [
  { id: 'operations', label: 'Operations' },
  { id: 'learners', label: 'Learners' },
  { id: 'findings', label: 'Findings' },
  { id: 'cases', label: 'Cases' },
  { id: 'outcomes', label: 'Outcomes' },
  { id: 'agent_runs', label: 'Agent Runs & Traces' },
  { id: 'monitoring', label: 'P2 Monitoring' },
  { id: 'admin', label: 'Admin · AI Configuration' },
]

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function BriefDisplay({ brief }: { brief: Data }) {
  const content = (brief.brief_content ?? {}) as Data
  const providerExplanation = (content.provider_explanation ?? null) as Data | null
  const evidenceRefs = asArray(brief.evidence_refs)
  const history = asArray(content.case_history)
  const learningEvidence = asArray(content.learning_evidence)
  const gaps = Array.isArray(content.evidence_gaps) ? (content.evidence_gaps as string[]) : []
  const limitations = Array.isArray(content.limitations) ? (content.limitations as string[]) : []

  return (
    <div className="p3-card">
      <div className="p1-heading">
        <div>
          <span className="p1-kicker">CASE BRIEF · REVISION {show(brief.case_revision)}</span>
          <h3>Brief {show(brief.id)}</h3>
        </div>
        <span className={`p3-badge ${brief.provider_executed ? 'ok' : 'warn'}`}>
          {show(brief.generation_mode)} · provider_executed={show(brief.provider_executed)}
        </span>
      </div>

      {providerExplanation && (
        <div>
          <h4>AI explanation summary (non-authoritative)</h4>
          <p>{show(providerExplanation.summary)}</p>
          {Array.isArray(providerExplanation.reasons) && providerExplanation.reasons.length > 0 && (
            <ul className="p3-list">
              {(providerExplanation.reasons as string[]).map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          )}
          <p className="p1-muted">{show(providerExplanation.confidence_note)}</p>
        </div>
      )}

      {history.length > 0 && (
        <div>
          <h4>Case timeline ({history.length})</h4>
          <ul className="p3-list">
            {history.map((ev, idx) => (
              <li key={idx}>
                rev {show(ev.revision)} · {show(ev.event_type)} ({show(ev.from_status)} → {show(ev.to_status)})
                {ev.reason ? ` — ${show(ev.reason)}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      {learningEvidence.length > 0 && (
        <div>
          <h4>Material learning evidence ({learningEvidence.length})</h4>
          <ul className="p3-list">
            {learningEvidence.map((item, idx) => (
              <li key={idx}>
                {show(item.kind)} rev {show(item.revision)} · attendance={show(item.attendance_rate)} · missed={show(item.missed_submissions)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {evidenceRefs.length > 0 && (
        <div>
          <h4>Verified evidence citations ({evidenceRefs.length})</h4>
          <div className="p1-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Source type</th>
                  <th>Source ID</th>
                  <th>Revision</th>
                </tr>
              </thead>
              <tbody>
                {evidenceRefs.map((ref, idx) => (
                  <tr key={idx}>
                    <td>{show(ref.source_type)}</td>
                    <td>{show(ref.source_id)}</td>
                    <td>{show(ref.revision)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {gaps.length > 0 && (
        <p className="p1-muted"><strong>Evidence gaps:</strong> {gaps.join(' ')}</p>
      )}
      {limitations.length > 0 && (
        <p className="p1-muted"><strong>Limitations:</strong> {limitations.join(' ')}</p>
      )}
    </div>
  )
}

export default function P1Workspace({ onBack }: { onBack: () => void }) {
  const [authenticated, setAuthenticated] = useState(Boolean(keycloak.authenticated))
  const [authInitializing, setAuthInitializing] = useState(true)

  const [institution, setInstitution] = useState('')
  const [program, setProgram] = useState('')
  const [cohort, setCohort] = useState('')
  const [availableInstitutions, setAvailableInstitutions] = useState<ScopeInstitution[]>([])
  const [tab, setTab] = useState<Tab>('operations')
  const [data, setData] = useState<unknown>(null)
  const [opsFindings, setOpsFindings] = useState<Data[]>([])
  const [selectedCaseDetail, setSelectedCaseDetail] = useState<Data | null>(null)
  const [selectedRunDetail, setSelectedRunDetail] = useState<Data | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [enrollment, setEnrollment] = useState('')
  const [concern, setConcern] = useState('')
  const [caseId, setCaseId] = useState('')
  const [revision, setRevision] = useState('1')
  const [action, setAction] = useState('start')
  const [reason, setReason] = useState('')
  const [findingId, setFindingId] = useState('')
  const [findingRevision, setFindingRevision] = useState('1')
  const [briefRunId, setBriefRunId] = useState('')
  const [briefId, setBriefId] = useState('')
  const [caseBrief, setCaseBrief] = useState<Data | null>(null)

  const request = useCallback(async (path: string, options: RequestInit = {}) => {
    const headers = new Headers(options.headers)
    const accessToken = await getFreshAccessToken()
    headers.set('Authorization', `Bearer ${accessToken}`)
    headers.set('X-Request-ID', crypto.randomUUID())
    if (options.body) headers.set('Content-Type', 'application/json')
    const response = await fetch(`/api/v1${path}`, { ...options, headers })
    const body = await response.json().catch(() => null) as Data | null
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${show(body?.detail)}`)
    }
    return body
  }, [])

  useEffect(() => {
    let active = true

    initializeKeycloak()
      .then(async (result) => {
        if (!active) return

        setAuthenticated(result)
        setAuthInitializing(false)

        if (result) {
          try {
            const context = await request('/context')
            const available = Array.isArray(context?.institutions)
              ? context.institutions as ScopeInstitution[]
              : []

            if (!active) return

            setAvailableInstitutions(available)

            const onlyInstitution = available.length === 1 ? available[0] : undefined
            const onlyProgram = onlyInstitution?.programs.length === 1
              ? onlyInstitution.programs[0]
              : undefined
            const onlyCohort = onlyProgram?.cohorts.length === 1
              ? onlyProgram.cohorts[0]
              : undefined

            setInstitution(onlyInstitution?.id ?? '')
            setProgram(onlyProgram?.id ?? '')
            setCohort(onlyCohort?.id ?? '')

            if (!available.length) {
              setError('Your account has no active institution access grant.')
            }
          } catch (e) {
            if (active) {
              setError(e instanceof Error ? e.message : 'Unable to load permitted academic choices.')
            }
          }
        }
      })
      .catch(() => {
        if (active) {
          setAuthInitializing(false)
          setError('Unable to connect to Keycloak. Check that the identity service is running.')
        }
      })

    return () => { active = false }
  }, [request])

  function filters(includeProgram = true) {
    const params = new URLSearchParams({ institution_id: institution.trim() })
    if (includeProgram && program.trim()) params.set('program_id', program.trim())
    if (cohort.trim()) params.set('cohort_id', cohort.trim())
    return `?${params}`
  }

  async function refresh(selectedTab: Tab = tab) {
    if (!authenticated || !institution.trim()) {
      setError('Sign in and select an authorized institution.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    setSelectedRunDetail(null)
    try {
      if (selectedTab === 'monitoring' || selectedTab === 'admin') {
        setData(null)
        return
      }
      if (selectedTab === 'operations') {
        const [summary, findingsResult] = await Promise.all([
          request(`/operations/summary${filters()}`),
          request(`/operations/findings${filters()}`),
        ])
        setData(summary)
        setOpsFindings(asArray(findingsResult?.items))
        return
      }
      const paths: Record<Tab, string> = {
        operations: `/operations/summary${filters()}`,
        learners: `/learners${filters()}`,
        findings: `/findings${filters()}`,
        cases: `/cases${filters()}`,
        outcomes: `/outcomes${filters()}`,
        agent_runs: `/agent-runs${filters()}`,
        monitoring: '',
        admin: '',
      }
      setData(await request(paths[selectedTab]))
    } catch (e) {
      setData(null)
      setError(e instanceof Error ? e.message : 'Request failed.')
    } finally {
      setLoading(false)
    }
  }

  async function exportLearners() {
    if (!authenticated || !institution.trim()) {
      setError('Sign in and select an authorized institution.')
      return
    }

    setLoading(true)
    setError('')
    setNotice('')

    try {
      const accessToken = await getFreshAccessToken()
      const response = await fetch(`/api/v1/learners/export${filters()}`, {
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'X-Request-ID': crypto.randomUUID(),
        },
      })

      if (!response.ok) {
        const body = await response.json().catch(() => null) as Data | null
        throw new Error(`HTTP ${response.status}: ${show(body?.detail)}`)
      }

      const csv = await response.blob()
      const url = URL.createObjectURL(csv)
      const link = document.createElement('a')
      link.href = url
      link.download = 'learners.csv'
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)

      const count = response.headers.get('X-Export-Count')
      setNotice(`CSV export successful. ${count ?? 'Unknown'} learner records exported.`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Learner CSV export failed.')
    } finally {
      setLoading(false)
    }
  }

  async function createCase(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const result = await request('/cases', {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: program.trim(),
          enrollment_id: enrollment.trim(),
          concern: concern.trim(),
        }),
      })
      setData(result)
      setNotice('Case creation request completed.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Case creation failed.')
    } finally {
      setLoading(false)
    }
  }

  async function submitAction(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const result = await request(`/cases/${encodeURIComponent(caseId.trim())}/actions`, {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: program.trim(),
          expected_revision: Number(revision),
          action: action.trim(),
          ...(reason.trim() ? { reason: reason.trim() } : {}),
        }),
      })
      setData(result)
      setNotice('Case action request completed.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Case action failed.')
    } finally {
      setLoading(false)
    }
  }

  async function loadMembersById(targetFindingId: string, targetRevision: string) {
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
        revision: targetRevision,
      })
      setData(await request(`/findings/${encodeURIComponent(targetFindingId.trim())}/members?${params}`))
      setNotice('Finding membership loaded using current access permissions.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load members.')
    } finally {
      setLoading(false)
    }
  }

  async function loadMembers(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    await loadMembersById(findingId, findingRevision)
  }

  async function inspectCase(targetCaseId: string) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const params = new URLSearchParams({ institution_id: institution.trim() })
      const detail = await request(`/cases/${encodeURIComponent(targetCaseId)}?${params}`)
      setSelectedCaseDetail(detail)
      setCaseId(targetCaseId)
      const caseRecord = (detail?.case ?? {}) as Data
      if (caseRecord.revision !== undefined) {
        setRevision(String(caseRecord.revision))
      }
      setNotice('Case detail and briefs loaded.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load case details.')
    } finally {
      setLoading(false)
    }
  }

  async function inspectAgentRun(runId: string) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const params = new URLSearchParams({ institution_id: institution.trim() })
      const detail = await request(`/agent-runs/${encodeURIComponent(runId)}?${params}`)
      setSelectedRunDetail(detail)
      setNotice('AgentRun details loaded.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load AgentRun details.')
    } finally {
      setLoading(false)
    }
  }

  async function prepareBriefForRun(runId: string, targetProgramId: string) {
    setLoading(true)
    setError('')
    setNotice('')
    setCaseBrief(null)
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
        program_id: targetProgramId.trim(),
      })
      const result = await request(
        `/agent-runs/${encodeURIComponent(runId.trim())}/case-brief?${params}`,
        { method: 'POST' },
      )
      setCaseBrief(result as Data)
      setBriefId(String(result?.id ?? ''))
      if (selectedCaseDetail?.case) {
        const c = selectedCaseDetail.case as Data
        if (typeof c.id === 'string') {
          const detail = await request(
            `/cases/${encodeURIComponent(c.id)}?institution_id=${encodeURIComponent(institution.trim())}`,
          )
          setSelectedCaseDetail(detail)
        }
      }
      setNotice('CaseBrief prepared successfully.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'CaseBrief preparation failed.')
    } finally {
      setLoading(false)
    }
  }

  async function prepareCaseBrief(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    await prepareBriefForRun(briefRunId, program)
  }

  async function retrieveCaseBrief(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    setCaseBrief(null)
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
      })
      const result = await request(
        `/case-briefs/${encodeURIComponent(briefId.trim())}?${params}`,
      )
      setCaseBrief(result as Data)
      setNotice('CaseBrief retrieved successfully after access checks.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'CaseBrief retrieval failed.')
    } finally {
      setLoading(false)
    }
  }

  const record = data && typeof data === 'object' && !Array.isArray(data) ? data as Data : null
  const items = record && Array.isArray(record.items) ? record.items : null

  return (
    <div className="p1-shell">
      <header className="p1-header">
        <div>
          <span className="p1-kicker">ACADEMIC OPERATIONS · P1–P3</span>
          <h1>CohortOps</h1>
          <p>Learner Success Operations Platform</p>
        </div>
        <button className="p1-secondary" onClick={onBack}>Open AA004 Demo</button>
        <button className="p1-secondary" onClick={() => void logoutKeycloak()}>Sign out</button>
      </header>

      <section className="p1-panel">
        <span className="p1-kicker">SECURE API CONNECTION</span>
        <h2>Institution connection</h2>
        <div className="p1-fields">
          <div className="wide">
            <strong>Identity provider</strong>
            <p>
              {authInitializing
                ? 'Connecting to Keycloak…'
                : authenticated
                  ? 'Signed in. Access tokens renew automatically.'
                  : 'Waiting for Keycloak sign-in…'}
            </p>
          </div>
          <label>Institution
            <select
              value={institution}
              disabled={!availableInstitutions.length || loading}
              onChange={e => {
                const selected = availableInstitutions.find(item => item.id === e.target.value)
                const programs = selected?.programs ?? []
                const nextProgram = programs.length === 1 ? programs[0] : undefined
                const cohorts = nextProgram?.cohorts ?? []
                setInstitution(e.target.value)
                setProgram(nextProgram?.id ?? '')
                setCohort(cohorts.length === 1 ? cohorts[0].id : '')
                setData(null)
                setOpsFindings([])
                setSelectedCaseDetail(null)
              }}
            >
              <option value="">Select institution</option>
              {availableInstitutions.map(item => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Program
            <select
              value={program}
              disabled={!institution || loading}
              onChange={e => {
                const selected = availableInstitutions
                  .find(item => item.id === institution)
                  ?.programs.find(item => item.id === e.target.value)
                const cohorts = selected?.cohorts ?? []
                setProgram(e.target.value)
                setCohort(cohorts.length === 1 ? cohorts[0].id : '')
                setData(null)
                setOpsFindings([])
                setSelectedCaseDetail(null)
              }}
            >
              <option value="">Select program</option>
              {availableInstitutions
                .find(item => item.id === institution)?.programs.map(item => (
                  <option key={item.id} value={item.id}>{item.name}</option>
                ))}
            </select>
          </label>
          <label>Cohort
            <select
              value={cohort}
              disabled={!program || loading}
              onChange={e => {
                setCohort(e.target.value)
                setData(null)
                setOpsFindings([])
              }}
            >
              <option value="">Select cohort</option>
              {availableInstitutions
                .find(item => item.id === institution)?.programs
                .find(item => item.id === program)?.cohorts.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.name} ({item.academic_year})
                  </option>
                ))}
            </select>
          </label>
        </div>
        <div className="p1-actions">
          <span>Token remains in memory and is not saved.</span>
          <button className="p1-primary" onClick={() => void refresh()} disabled={loading}>
            {loading ? 'Loading…' : 'Connect / Refresh'}
          </button>
        </div>
      </section>

      <nav className="p1-tabs">
        {tabs.map(item => (
          <button key={item.id} className={tab === item.id ? 'active' : ''}
            onClick={() => { setTab(item.id); void refresh(item.id) }}>{item.label}</button>
        ))}
      </nav>

      {error && <div className="p1-error" role="alert">{error}</div>}
      {notice && <div className="p1-notice" role="status">{notice}</div>}

      <main>
        {tab === 'monitoring' ? (
          <P2Monitoring institution={institution} program={program} cohort={cohort} />
        ) : tab === 'admin' ? (
          <P3AdminConfiguration
            institution={institution}
            program={program}
            request={request}
          />
        ) : <>
        <section className="p1-panel">
          <div className="p1-heading">
            <div><span className="p1-kicker">LIVE BACKEND DATA</span><h2>{tabs.find(t => t.id === tab)?.label}</h2></div>
            <div className="p1-heading-actions">
              {tab === 'learners' && (
                <button
                  className="p1-primary"
                  type="button"
                  onClick={() => void exportLearners()}
                  disabled={loading || !authenticated || !institution}
                >
                  {loading ? 'Working…' : 'Export CSV'}
                </button>
              )}
              <button className="p1-secondary" onClick={() => void refresh()} disabled={loading}>Refresh</button>
            </div>
          </div>

          {record && tab === 'operations' && (
            <div className="p1-metrics">
              {['learners', 'active_enrollments', 'open_cases', 'signals', 'open_follow_ups'].map(key => (
                <div className="p1-metric" key={key}>
                  <span>{key.replaceAll('_', ' ')}</span>
                  <strong>{show(record[key])}</strong>
                </div>
              ))}
            </div>
          )}

          {tab === 'operations' && (
            <div className="p3-grid">
              <h3>Cohort findings &amp; verified investigations</h3>
              {opsFindings.length ? opsFindings.map((finding, idx) => {
                const inv = (finding.investigation ?? null) as Data | null
                const expl = (inv?.explanation ?? null) as Data | null
                const fId = typeof finding.finding_id === 'string' ? finding.finding_id : ''
                const fRev = typeof finding.revision === 'number' ? String(finding.revision) : '1'
                return (
                  <article className="p3-card" key={`${fId}-${idx}`}>
                    <div className="p1-heading">
                      <div>
                        <span className="p1-kicker">
                          COHORT {show(finding.cohort_name)} · POLICY REV {show(finding.policy_revision)}
                        </span>
                        <h4>{show(finding.concern)}</h4>
                      </div>
                      <span className={`p3-badge ${finding.coverage_status === 'complete' ? 'ok' : 'warn'}`}>
                        coverage={show(finding.coverage_status)}
                      </span>
                    </div>
                    <p>
                      <strong>{show(finding.visible_affected_count)}</strong> affected learners ·{' '}
                      <strong>{show(finding.open_case_count)}</strong> with open cases ·{' '}
                      <strong>{show(finding.without_case_count)}</strong> without open case
                      {finding.visibility_reduced === true && ' (filtered by current access)'}
                    </p>
                    {inv && (
                      <div>
                        <span className={`p3-badge ${inv.status === 'validated' ? 'ok' : 'warn'}`}>
                          Investigation: {show(inv.status)} · provider_executed={show(inv.provider_executed)}
                        </span>
                        {expl && (
                          <>
                            <p>{show(expl.summary)}</p>
                            {Array.isArray(expl.reasons) && expl.reasons.length > 0 && (
                              <ul className="p3-list">
                                {(expl.reasons as string[]).map((r, rIdx) => (
                                  <li key={rIdx}>{r}</li>
                                ))}
                              </ul>
                            )}
                          </>
                        )}
                      </div>
                    )}
                    {fId && (
                      <div className="p1-actions">
                        <button
                          className="p1-primary"
                          type="button"
                          disabled={loading}
                          onClick={() => {
                            setTab('findings')
                            setFindingId(fId)
                            setFindingRevision(fRev)
                            void loadMembersById(fId, fRev)
                          }}
                        >
                          Inspect affected learners →
                        </button>
                      </div>
                    )}
                  </article>
                )
              }) : (
                <p className="p1-muted">No cohort findings available in your current scope.</p>
              )}
            </div>
          )}

          {items ? (
            <div className="p1-table-wrap">
              <table>
                <thead><tr>
                  {Object.keys((items[0] && typeof items[0] === 'object' ? items[0] : { result: '' }) as Data)
                    .map(key => <th key={key}>{key.replaceAll('_', ' ')}</th>)}
                  {(tab === 'findings' || tab === 'cases' || tab === 'agent_runs') && <th>Action</th>}
                </tr></thead>
                <tbody>
                  {items.length ? items.map((item, i) => {
                    const row = item as Data
                    const rowFindingId = typeof row.finding_id === 'string' ? row.finding_id : ''
                    const rowRevision = typeof row.revision === 'number' ? String(row.revision) : '1'
                    const rowId = typeof row.id === 'string' ? row.id : ''
                    return (
                      <tr key={i}>
                        {Object.entries(row).map(([key, value]) => (
                          <td key={key}>{show(value)}</td>
                        ))}
                        {tab === 'findings' && (
                          <td>
                            <button
                              className="p1-secondary"
                              type="button"
                              disabled={!rowFindingId || loading}
                              onClick={() => {
                                setFindingId(rowFindingId)
                                setFindingRevision(rowRevision)
                                setNotice('Finding selected. You can now load its visible members.')
                                setError('')
                              }}
                            >
                              Select
                            </button>
                          </td>
                        )}
                        {tab === 'cases' && (
                          <td>
                            <button
                              className="p1-secondary"
                              type="button"
                              disabled={!rowId || loading}
                              onClick={() => void inspectCase(rowId)}
                            >
                              Inspect brief
                            </button>
                          </td>
                        )}
                        {tab === 'agent_runs' && (
                          <td>
                            <button
                              className="p1-secondary"
                              type="button"
                              disabled={!rowId || loading}
                              onClick={() => void inspectAgentRun(rowId)}
                            >
                              Inspect run
                            </button>
                          </td>
                        )}
                      </tr>
                    )
                  }) : <tr><td colSpan={13}>No records returned.</td></tr>}
                </tbody>
              </table>
            </div>
          ) : (data !== null && tab !== 'operations') ? <pre className="p1-json">{JSON.stringify(data, null, 2)}</pre>
            : (tab !== 'operations' && <p className="p1-muted">Connect with an authorized account to load real records.</p>)}

          {record?.scope_rechecked === true && <p className="p1-muted">Current access scope rechecked by backend.</p>}
        </section>

        {tab === 'agent_runs' && selectedRunDetail && (
          <section className="p1-panel">
            <span className="p1-kicker">RESTRICTED OPERATIONS VIEW</span>
            <h2>AgentRun Detail · {show(selectedRunDetail.id)}</h2>
            <p>
              <strong>Capability:</strong> {show(selectedRunDetail.capability)} ·{' '}
              <strong>Status:</strong> {show(selectedRunDetail.status)} ·{' '}
              <strong>Provider executed:</strong> {show(selectedRunDetail.provider_executed)}
            </p>
            {selectedRunDetail.trace_visible === true ? (
              <pre className="p1-json">{JSON.stringify(selectedRunDetail, null, 2)}</pre>
            ) : (
              <p className="p1-muted">
                Restricted diagnostic trace fields are hidden unless you hold
                technical_operator or configuration_administrator access.
              </p>
            )}
          </section>
        )}

        {tab === 'cases' && selectedCaseDetail && (
          <section className="p1-panel">
            <span className="p1-kicker">CASE DETAIL &amp; EVIDENCE-LINKED BRIEF</span>
            <h2>Case {show((selectedCaseDetail.case as Data | undefined)?.id)}</h2>
            <p>
              <strong>Concern:</strong> {show((selectedCaseDetail.case as Data | undefined)?.concern)} ·{' '}
              <strong>Status:</strong> {show((selectedCaseDetail.case as Data | undefined)?.status)} ·{' '}
              <strong>Revision:</strong> {show((selectedCaseDetail.case as Data | undefined)?.revision)}
            </p>

            <h3>Associated AgentRuns</h3>
            {asArray(selectedCaseDetail.agent_runs).length ? (
              <div className="p1-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Run ID</th>
                      <th>Trigger rev</th>
                      <th>Status</th>
                      <th>Provider executed</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {asArray(selectedCaseDetail.agent_runs).map((runRow, idx) => (
                      <tr key={idx}>
                        <td>{show(runRow.id)}</td>
                        <td>{show(runRow.trigger_revision)}</td>
                        <td>{show(runRow.status)}</td>
                        <td>{show(runRow.provider_executed)}</td>
                        <td>
                          <button
                            className="p1-primary"
                            type="button"
                            disabled={loading || typeof runRow.id !== 'string'}
                            onClick={() => void prepareBriefForRun(
                              String(runRow.id),
                              String(runRow.program_id ?? program),
                            )}
                          >
                            Prepare CaseBrief
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="p1-muted">No preparation AgentRuns recorded for this case yet.</p>
            )}

            <h3>Persisted CaseBriefs</h3>
            <div className="p3-grid">
              {asArray(selectedCaseDetail.briefs).length ? (
                asArray(selectedCaseDetail.briefs).map((b, idx) => (
                  <BriefDisplay key={String(b.id ?? idx)} brief={b} />
                ))
              ) : (
                <p className="p1-muted">No CaseBrief has been prepared for this case yet.</p>
              )}
            </div>
          </section>
        )}

        {tab === 'cases' && (
          <div className="p1-two">
            <section className="p1-panel">
              <span className="p1-kicker">CASE INTAKE</span><h2>Create a support case</h2>
              <form className="p1-form" onSubmit={createCase}>
                <label>Enrollment UUID<input required value={enrollment} onChange={e => setEnrollment(e.target.value)} /></label>
                <label>Concern<input required value={concern} onChange={e => setConcern(e.target.value)} /></label>
                <button className="p1-primary" disabled={loading || !authenticated || !institution || !program}>Create case</button>
              </form>
              <p className="p1-muted">Uses the authenticated API and an idempotency key.</p>
            </section>
            <section className="p1-panel">
              <span className="p1-kicker">CASE WORKFLOW</span><h2>Submit a case action</h2>
              <form className="p1-form" onSubmit={submitAction}>
                <label>Case UUID<input required value={caseId} onChange={e => setCaseId(e.target.value)} /></label>
                <label>Expected revision<input required type="number" min="1" value={revision} onChange={e => setRevision(e.target.value)} /></label>
                <label>Action value<input required value={action} onChange={e => setAction(e.target.value)} /></label>
                <label>Reason, if required<input value={reason} onChange={e => setReason(e.target.value)} /></label>
                <button className="p1-primary" disabled={loading || !authenticated || !institution || !program}>Submit action</button>
              </form>
              <p className="p1-muted">Backend checks current authorization and expected revision.</p>
            </section>
          </div>
        )}

        {tab === 'cases' && (
          <section className="p1-panel">
            <span className="p1-kicker">P3 · LEARNER CASE PREPARATION (DIRECT LOOKUP)</span>
            <h2>Evidence-linked CaseBrief</h2>
            <form className="p1-inline" onSubmit={prepareCaseBrief}>
              <label>Agent Run UUID
                <input required value={briefRunId}
                  onChange={e => setBriefRunId(e.target.value)} />
              </label>
              <button className="p1-primary"
                disabled={loading || !authenticated || !institution || !program}>
                Prepare CaseBrief
              </button>
            </form>
            <form className="p1-inline" onSubmit={retrieveCaseBrief}>
              <label>CaseBrief UUID
                <input required value={briefId}
                  onChange={e => setBriefId(e.target.value)} />
              </label>
              <button className="p1-primary"
                disabled={loading || !authenticated || !institution}>
                Retrieve CaseBrief
              </button>
            </form>
            {caseBrief && <BriefDisplay brief={caseBrief} />}
            <p className="p1-muted">
              CaseBriefs are deterministic and immutable. Current access is
              rechecked by the backend. This workflow does not perform
              autonomous case actions.
            </p>
          </section>
        )}
        {tab === 'findings' && (
          <section className="p1-panel">
            <span className="p1-kicker">FINDING MEMBERSHIP</span><h2>Review visible finding members</h2>
            <form className="p1-inline" onSubmit={loadMembers}>
              <label>Finding UUID<input required value={findingId} onChange={e => setFindingId(e.target.value)} /></label>
              <label>Revision<input required type="number" min="1" value={findingRevision} onChange={e => setFindingRevision(e.target.value)} /></label>
              <button className="p1-primary" disabled={loading || !authenticated || !institution}>Load members</button>
            </form>
          </section>
        )}
        </>}
      </main>
      <footer className="p1-footer">CohortOps P1–P3 · Authenticated API workspace · No synthetic records</footer>
    </div>
  )
}
