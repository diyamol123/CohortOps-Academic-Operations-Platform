import { useCallback, useEffect, useState } from 'react'
import { getFreshAccessToken } from './keycloak'

type Row = Record<string, unknown>
type ListResponse = { items?: Row[]; count?: number }

function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function RecordsTable({ title, rows, empty }: {
  title: string
  rows: Row[]
  empty: string
}) {
  const columns = rows.length ? Object.keys(rows[0]) : []
  return (
    <section className="p1-panel">
      <div className="p2-section-heading">
        <h2>{title}</h2>
        <span>{rows.length} records</span>
      </div>
      {rows.length ? (
        <div className="p1-table-wrap">
          <table>
            <thead><tr>{columns.map(key =>
              <th key={key}>{key.replaceAll('_', ' ')}</th>
            )}</tr></thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={String(row.id ?? row.connector_id ?? index)}>
                  {columns.map(key =>
                    <td key={key}>{display(row[key])}</td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="p1-muted">{empty}</p>}
    </section>
  )
}

export default function P2Monitoring({
  institution, program, cohort,
}: {
  institution: string
  program: string
  cohort: string
}) {
  const [data, setData] = useState<Record<string, ListResponse> | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [lastLoaded, setLastLoaded] = useState('')

  const [connectorKey, setConnectorKey] = useState('p2-synthetic-attendance')
  const [connectorId, setConnectorId] = useState('')
  const [connectors, setConnectors] = useState<Row[]>([])
  const [configurationId, setConfigurationId] = useState('')
  const [revision, setRevision] = useState(1)
  const [fixtureJson, setFixtureJson] = useState(() => JSON.stringify({
    connector_key: 'p2-synthetic-attendance',
    adapter: 'fixture',
    synthetic_fixture: true,
    field_mappings: {
      enrollment_id: 'enrollment_id',
      external_event_id: 'external_event_id',
      revision: 'revision',
      kind: 'kind',
      occurred_at: 'occurred_at',
      attendance_rate: 'attendance_rate',
      provenance: 'provenance',
    },
    records: [{
      enrollment_id: '77c2e06c-83d1-58f3-9783-3d7c5eb17ba1',
      external_event_id: 'fixture:p2-attendance-001',
      revision: 1,
      kind: 'attendance',
      occurred_at: '2026-12-15T09:00:00Z',
      attendance_rate: 82.5,
      provenance: { source: 'synthetic_fixture' },
    }],
    watermark: 'p2-fixture-watermark-001',
  }, null, 2))

  const request = useCallback(async (
    path: string,
    method = 'GET',
    body?: unknown,
  ) => {
    const token = await getFreshAccessToken()
    const response = await fetch(`/api/v1/${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
        'X-Request-ID': crypto.randomUUID(),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    const result = await response.json().catch(() => null)
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${display(result?.detail ?? 'Request failed')}`)
    }
    return result
  }, [])

  const load = useCallback(async () => {
    if (!institution || !program || !cohort) {
      setError('Select an authorized institution, program and cohort first.')
      return
    }
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({
        institution_id: institution,
        program_id: program,
        cohort_id: cohort,
      })
      const base = `connector-monitoring`
      const [health, checkpoints, quarantine, policyRuns, refreshRuns, connectorResult] =
        await Promise.all([
          request(`${base}/health?${params}`),
          request(`${base}/checkpoints?${params}`),
          request(`${base}/quarantine?${params}`),
          request(`${base}/policy-runs?${params}`),
          request(
            `connector-refresh?institution_id=${encodeURIComponent(institution)}&program_id=${encodeURIComponent(program)}&cohort_id=${encodeURIComponent(cohort)}`,
          ),
          request(`connectors?institution_id=${encodeURIComponent(institution)}&program_id=${encodeURIComponent(program)}`),
        ])
      const availableConnectors: Row[] = Array.isArray(connectorResult?.items)
        ? connectorResult.items
        : []
      setConnectors(availableConnectors)
      const selectedConnector =
        availableConnectors.find(item => item.connector_key === 'p2-synthetic-attendance') ??
        availableConnectors.find(item => item.status === 'active')
      if (selectedConnector) {
        setConnectorId(String(selectedConnector.id ?? ''))
        setConnectorKey(String(selectedConnector.connector_key ?? ''))
      } else {
        setConnectorId('')
        setConnectorKey('')
      }
      setData({ health, checkpoints, quarantine, policyRuns, refreshRuns })
      setLastLoaded(new Date().toLocaleString())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load monitoring data.')
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [institution, program, cohort, request])

  useEffect(() => {
    void load()
  }, [load])

  async function createConfiguration() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const content = JSON.parse(fixtureJson)
      if (content.connector_key !== connectorKey.trim()) {
        throw new Error('Configuration connector_key must match the registered connector key.')
      }
      if (content.adapter !== 'fixture' || content.synthetic_fixture !== true) {
        throw new Error('Use the explicitly declared synthetic fixture adapter.')
      }
      const result = await request('configurations', 'POST', {
        institution_id: institution,
        program_id: program,
        kind: 'connector',
        content,
        credential_binding: null,
      })
      setConfigurationId(result.id)
      setRevision(result.revision)
      setNotice(`Draft configuration created. ID: ${result.id}; revision: ${result.revision}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Configuration creation failed.')
    } finally {
      setBusy(false)
    }
  }

  async function testConfiguration() {
    if (!configurationId) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await request(
        `configurations/${configurationId}/test`,
        'POST',
        { expected_revision: revision },
      )
      setNotice(`Configuration test: ${result.status}. Result: ${display(result.test_result)}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Configuration test failed.')
    } finally {
      setBusy(false)
    }
  }

  async function publishConfiguration() {
    if (!configurationId) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await request(
        `configurations/${configurationId}/publish`,
        'POST',
        { expected_revision: revision },
      )
      setNotice(`Publication response: ${result.status}; published revision ${result.published_revision}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Configuration publication failed.')
    } finally {
      setBusy(false)
    }
  }

  async function queueRefresh() {
    if (!connectorId) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await request('connector-refresh', 'POST', {
        institution_id: institution,
        connector_id: connectorId,
      })
      setNotice(`Refresh request queued: ${result.id}. Status: ${result.status}. Queueing does not mean execution is complete.`)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Refresh request failed.')
    } finally {
      setBusy(false)
    }
  }

  const health = data?.health.items ?? []
  const checkpoints = data?.checkpoints.items ?? []
  const quarantine = data?.quarantine.items ?? []
  const policyRuns = data?.policyRuns.items ?? []
  const refreshRuns = data?.refreshRuns.items ?? []
  const freshCount = health.filter(row => row.status === 'fresh').length
  const staleCount = health.filter(row => row.status === 'stale').length

  return (
    <div className="p2-monitoring">
      <section className="p1-panel">
        <div className="p1-heading">
          <div>
            <span className="p1-kicker">PHASE P2 · CONNECTED ACADEMIC MONITORING</span>
            <h2>Connector management and monitoring</h2>
            <p className="p1-muted">
              Register a connector, configure a synthetic feed, test and publish
              its revision, and request a refresh.
            </p>
          </div>
          <button className="p1-primary" type="button"
            onClick={() => void load()} disabled={loading || busy}>
            {loading ? 'Loading…' : 'Refresh monitoring'}
          </button>
        </div>
        {error && <div className="p1-error" role="alert">{error}</div>}
        {notice && <div className="p1-notice" role="status">{notice}</div>}
        <div className="p2-metrics">
          <div className="p1-metric"><span>Connectors monitored</span><strong>{health.length}</strong></div>
          <div className="p1-metric"><span>Fresh feeds</span><strong>{freshCount}</strong></div>
          <div className="p1-metric"><span>Stale feeds</span><strong>{staleCount}</strong></div>
          <div className="p1-metric"><span>Quarantined records</span><strong>{quarantine.length}</strong></div>
          <div className="p1-metric"><span>Policy evaluations</span><strong>{policyRuns.length}</strong></div>
        </div>
        <p className="p1-muted">
          {lastLoaded ? `Last loaded: ${lastLoaded}` : 'Monitoring data not loaded yet.'}
        </p>
      </section>

      <section className="p1-panel">
        <h2>1. Select existing connector</h2>
        <label htmlFor="p2-connector-select">Connector</label>
        <select
          id="p2-connector-select"
          value={connectorId}
          disabled={busy || loading}
          onChange={e => {
            const selected = connectors.find(item => String(item.id) === e.target.value)
            if (!selected) return
            const key = String(selected.connector_key ?? '')
            setConnectorId(String(selected.id ?? ''))
            setConnectorKey(key)
            setConfigurationId('')
            setRevision(1)
            setFixtureJson(current => {
              try {
                const content = JSON.parse(current)
                content.connector_key = key
                return JSON.stringify(content, null, 2)
              } catch {
                return current
              }
            })
            setNotice(`Selected connector: ${String(selected.name ?? key)}`)
          }}
        >
          <option value="">Select a connector</option>
          {connectors.map(item => (
            <option key={String(item.id)} value={String(item.id)}>
              {String(item.name ?? item.connector_key ?? item.id)}
              {' — '}{String(item.status ?? 'unknown')}
            </option>
          ))}
        </select>
        {connectorId && (
          <p className="p1-muted">
            Selected connector ID: {connectorId}
            {' · Key: '}{connectorKey}
          </p>
        )}
      </section>

      <section className="p1-panel">
        <h2>2. Synthetic fixture configuration</h2>
        <p className="p1-muted">
          Edit the JSON. For a real sync demonstration, include a valid enrollment_id
          or a mapped external_student_id, plus external_event_id, revision, kind,
          occurred_at and provenance in each record.
        </p>
        <textarea rows={16} value={fixtureJson}
          onChange={e => setFixtureJson(e.target.value)}
          spellCheck={false} />
        <button className="p1-primary" type="button"
          disabled={busy || !connectorId}
          onClick={() => void createConfiguration()}>
          Create configuration draft
        </button>
        {configurationId && (
          <p className="p1-muted">
            Configuration: {configurationId}; revision: {revision}
          </p>
        )}
        <div className="p1-heading-actions">
          <button className="p1-secondary" type="button"
            disabled={busy || !configurationId}
            onClick={() => void testConfiguration()}>
            Test configuration
          </button>
          <button className="p1-primary" type="button"
            disabled={busy || !configurationId}
            onClick={() => void publishConfiguration()}>
            Publish tested revision
          </button>
        </div>
      </section>

      <section className="p1-panel">
        <h2>3. Synchronization</h2>
        <p className="p1-muted">
          A refresh request is queued. Check the run history below for its actual
          execution status and any failure code.
        </p>
        <button className="p1-primary" type="button"
          disabled={busy || !connectorId}
          onClick={() => void queueRefresh()}>
          Queue connector refresh
        </button>
      </section>

      <RecordsTable title="Feed health and synchronization" rows={health}
        empty="No connector feed-health records are available." />
      <RecordsTable title="Synchronization checkpoints" rows={checkpoints}
        empty="No saved synchronization checkpoints are available." />
      <RecordsTable title="Quarantine review" rows={quarantine}
        empty="No quarantined records are available." />
      <RecordsTable title="Cohort policy evaluations" rows={policyRuns}
        empty="No policy evaluations have been recorded for this institution." />
      <RecordsTable title="Connector refresh run history" rows={refreshRuns}
        empty="No connector refresh requests are recorded." />
    </div>
  )
}
