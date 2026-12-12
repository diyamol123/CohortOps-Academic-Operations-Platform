import { useEffect, useState, type FormEvent } from 'react'
import { getFreshAccessToken, initializeKeycloak, keycloak, logoutKeycloak } from './keycloak'
import './P1Workspace.css'
import P2Monitoring from './P2Monitoring'

type Tab = 'operations' | 'learners' | 'findings' | 'cases' | 'outcomes' | 'monitoring'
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
  { id: 'monitoring', label: 'P2 Monitoring' },
]

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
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
  }, [])

  async function request(path: string, options: RequestInit = {}) {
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
  }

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
    try {
      if (selectedTab === 'monitoring') {
        setData(null)
        return
      }
      const paths: Record<Tab, string> = {
        operations: `/operations/summary${filters()}`,
        learners: `/learners${filters()}`,
        findings: `/findings${filters()}`,
        cases: `/cases${filters()}`,
        outcomes: `/outcomes${filters()}`,
        monitoring: '',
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

  async function loadMembers(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
        revision: findingRevision,
      })
      setData(await request(`/findings/${encodeURIComponent(findingId.trim())}/members?${params}`))
      setNotice('Finding membership loaded using current access permissions.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load members.')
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
          <span className="p1-kicker">ACADEMIC OPERATIONS · PHASE P1</span>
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

          {items ? (
            <div className="p1-table-wrap">
              <table>
                <thead><tr>
                  {Object.keys((items[0] && typeof items[0] === 'object' ? items[0] : { result: '' }) as Data)
                    .map(key => <th key={key}>{key.replaceAll('_', ' ')}</th>)}
                  {tab === 'findings' && <th>Action</th>}
                </tr></thead>
                <tbody>
                  {items.length ? items.map((item, i) => {
                    const row = item as Data
                    const rowFindingId = typeof row.finding_id === 'string' ? row.finding_id : ''
                    const rowRevision = typeof row.revision === 'number' ? String(row.revision) : '1'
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
                      </tr>
                    )
                  }) : <tr><td colSpan={tab === 'findings' ? 12 : 11}>No records returned.</td></tr>}
                </tbody>
              </table>
            </div>
          ) : data !== null ? <pre className="p1-json">{JSON.stringify(data, null, 2)}</pre>
            : <p className="p1-muted">Connect with an authorized account to load real records.</p>}

          {record?.scope_rechecked === true && <p className="p1-muted">Current access scope rechecked by backend.</p>}
        </section>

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
      <footer className="p1-footer">CohortOps P1 · Authenticated API workspace · No synthetic records</footer>
    </div>
  )
}
