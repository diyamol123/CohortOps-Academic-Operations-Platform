import { useCallback, useEffect, useState } from 'react'
import { getFreshAccessToken } from './keycloak'
import { formatDateTime, humanizeCode, shortHandle } from './ui/enterpriseModel'

type Row = Record<string, unknown>
type ListResponse = { items?: Row[]; count?: number }

function formatResultSummary(summary: Row): string {
  const metric = typeof summary.metric === 'string' ? humanizeCode(summary.metric) : ''
  const threshold = summary.threshold && typeof summary.threshold === 'object' ? (summary.threshold as Row) : null
  const cohorts = summary.cohorts && typeof summary.cohorts === 'object' ? Object.values(summary.cohorts as Record<string, Row>) : []
  const parts: string[] = []
  if (metric) parts.push(metric)
  if (threshold && threshold.value !== undefined) {
    parts.push(`threshold ${String(threshold.operator ?? '')} ${String(threshold.value)}`.trim())
  }
  const c = cohorts[0]
  if (c && typeof c === 'object') {
    if (c.mean_attendance_rate !== null && c.mean_attendance_rate !== undefined) {
      parts.push(`mean attendance ${String(c.mean_attendance_rate)}%`)
    }
    if (c.records_with_missed_submissions !== undefined) {
      parts.push(`${String(c.records_with_missed_submissions)} missed-submission record(s)`)
    }
  } else if (cohorts.length === 0) {
    parts.push('no cohort slices evaluated')
  }
  return parts.length ? parts.join(' · ') : JSON.stringify(summary)
}

function formatCellValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if ((key.includes('threshold_seconds') || key.includes('limit_seconds')) && typeof value === 'number') {
    const hrs = Math.round(value / 3600)
    return `${hrs}h (${value}s)`
  }
  if (key === 'last_failure_code' || key === 'failure_code') {
    return humanizeCode(value)
  }
  if ((key.endsWith('_at') || key === 'created_at' || key === 'updated_at') && typeof value === 'string') {
    return formatDateTime(value)
  }
  if ((key === 'id' || key.endsWith('_id')) && typeof value === 'string' && value.length > 20) {
    return shortHandle(value, key.startsWith('connector') ? 'CON' : 'ID')
  }
  if (key === 'result_summary' && typeof value === 'object' && value !== null && !Array.isArray(value)) {
    return formatResultSummary(value as Row)
  }
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function statusPillClass(key: string, value: unknown): string | null {
  if (key !== 'status' && key !== 'freshness_status') return null
  const s = String(value ?? '').toLowerCase()
  if (s === 'fresh' || s === 'completed' || s === 'active' || s === 'succeeded' || s === 'pass') return 'co-pill-ok'
  if (s === 'stale' || s === 'failed' || s === 'error') return 'co-pill-danger'
  if (s === 'queued' || s === 'running' || s === 'partial' || s === 'warn') return 'co-pill-warn'
  return 'co-pill-neutral'
}

function RecordsCard({
  eyebrow,
  title,
  rows,
  empty,
}: {
  eyebrow: string
  title: string
  rows: Row[]
  empty: string
}) {
  const columns = rows.length ? Object.keys(rows[0]) : []
  return (
    <section className="co-card">
      <div className="co-card-head">
        <div>
          <span className="co-page-eyebrow">{eyebrow}</span>
          <h2>{title}</h2>
        </div>
        <span className="co-pill co-pill-neutral">{rows.length} records</span>
      </div>
      {rows.length ? (
        <div className="p1-table-wrap">
          <table>
            <thead>
              <tr>
                {columns.map(key => (
                  <th key={key}>{humanizeCode(key)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={String(row.id ?? row.connector_id ?? index)}>
                  {columns.map(key => {
                    const pillCls = statusPillClass(key, row[key])
                    return (
                      <td key={key}>
                        {pillCls ? (
                          <span className={`co-pill ${pillCls}`}>{humanizeCode(row[key])}</span>
                        ) : (
                          formatCellValue(key, row[key])
                        )}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="co-empty-box">{empty}</div>
      )}
    </section>
  )
}

export default function P2Monitoring({
  institution,
  program,
  cohort,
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
      const detail = result?.detail
      throw new Error(`HTTP ${response.status}: ${typeof detail === 'object' ? JSON.stringify(detail) : String(detail ?? 'Request failed')}`)
    }
    return result
  }, [])

  const load = useCallback(async () => {
    if (!institution || !program || !cohort) {
      setError('Select an authorized institution, programme, and batch/cohort in the scope bar above.')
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
      setLastLoaded(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load data connector monitoring.')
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
        throw new Error('Configuration connector_key must match the selected connector key.')
      }
      if (content.adapter !== 'fixture' || content.synthetic_fixture !== true) {
        throw new Error('Use the declared synthetic fixture adapter.')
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
      setNotice(`Connector feed draft ${shortHandle(result.id, 'CFG')} created (Rev #${result.revision}).`)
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
      setNotice(`Connector test ${humanizeCode(result.status)}.`)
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
      setNotice(`Connector feed revision #${result.published_revision} published (${humanizeCode(result.status)}).`)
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
      setNotice(`Sync refresh ${shortHandle(result.id, 'RUN')} queued (${humanizeCode(result.status)}). Monitor run history below.`)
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

  let fixtureSummary: { adapter: string; records: number; watermark: string }
  try {
    const parsed = JSON.parse(fixtureJson) as Row
    fixtureSummary = {
      adapter: String(parsed.adapter ?? 'fixture'),
      records: Array.isArray(parsed.records) ? parsed.records.length : 0,
      watermark: String(parsed.watermark ?? '—'),
    }
  } catch {
    fixtureSummary = { adapter: 'Invalid JSON', records: 0, watermark: 'Check syntax' }
  }

  return (
    <div className="co-stack">
      <div className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">DATA CONNECTORS &amp; FEED MONITORING</span>
            <h2>Academic Data Sources &amp; Sync Health</h2>
            <p className="co-page-subtitle">
              Read-only integration health, data freshness checkpoints, quarantined records, and synthetic feed controls.
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            {lastLoaded && <span className="co-pill co-pill-neutral">Loaded {lastLoaded}</span>}
            <button
              className="co-btn-secondary"
              type="button"
              onClick={() => void load()}
              disabled={loading || busy}
            >
              {loading ? 'Refreshing…' : 'Refresh Monitoring'}
            </button>
          </div>
        </div>

        {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
        {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

        <div className="co-kpi-grid" style={{ marginBottom: 0 }}>
          <div className="co-kpi-card">
            <span className="co-kpi-label">Monitored Connectors</span>
            <strong className="co-kpi-value">{health.length}</strong>
            <span className="co-kpi-foot">Active read-only academic feeds</span>
          </div>
          <div className="co-kpi-card">
            <span className="co-kpi-label">Fresh Data Feeds</span>
            <strong className="co-kpi-value" style={{ color: 'var(--co-ok-ink)' }}>{freshCount}</strong>
            <span className="co-kpi-foot">Within freshness threshold</span>
          </div>
          <div className="co-kpi-card">
            <span className="co-kpi-label">Stale Feeds</span>
            <strong className="co-kpi-value" style={staleCount > 0 ? { color: 'var(--co-danger-ink)' } : undefined}>
              {staleCount}
            </strong>
            <span className="co-kpi-foot">{staleCount > 0 ? 'Requires connector sync check' : 'All feeds current'}</span>
          </div>
          <div className="co-kpi-card">
            <span className="co-kpi-label">Quarantined Records</span>
            <strong className="co-kpi-value" style={quarantine.length > 0 ? { color: 'var(--co-warn-ink)' } : undefined}>
              {quarantine.length}
            </strong>
            <span className="co-kpi-foot">{policyRuns.length} policy evaluations logged</span>
          </div>
        </div>
      </div>

      {/* Connector Selection + Sync Operations vs Synthetic Feed Fixture Setup */}
      <div className="co-sub-two">
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">STEP 1 · CONNECTOR SELECTION &amp; SYNC</span>
              <h2>Active Data Connector</h2>
            </div>
            {connectorId && <span className="co-pill co-pill-ok">Ready</span>}
          </div>

          <label className="co-field-inline" htmlFor="p2-connector-select" style={{ marginBottom: 14 }}>
            <span>Registered Connector</span>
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
              <option value="">Select a connector…</option>
              {connectors.map(item => (
                <option key={String(item.id)} value={String(item.id)}>
                  {String(item.name ?? item.connector_key ?? item.id)} ({humanizeCode(item.status ?? 'unknown')})
                </option>
              ))}
            </select>
          </label>

          {connectorId && (
            <div className="co-meta-strip">
              <span><strong>Handle:</strong> <span className="co-handle">{shortHandle(connectorId, 'CON')}</span></span>
              <span><strong>Connector Key:</strong> {connectorKey}</span>
            </div>
          )}

          <p style={{ fontSize: 12, color: 'var(--co-ink-muted)', marginTop: 0 }}>
            Queuing a refresh triggers bounded read-only ingestion checks. Check the Refresh Run History ledger below for outcome status.
          </p>

          <button
            className="co-btn-primary"
            type="button"
            disabled={busy || !connectorId}
            onClick={() => void queueRefresh()}
          >
            Queue Connector Refresh
          </button>
        </section>

        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">STEP 2 · SYNTHETIC FEED CONFIGURATION</span>
              <h2>Feed Mapping &amp; Publish Lifecycle</h2>
            </div>
            {configurationId && (
              <span className="co-pill co-pill-info">{shortHandle(configurationId, 'CFG')} · Rev #{revision}</span>
            )}
          </div>

          <div className="co-meta-strip">
            <span><strong>Adapter:</strong> {fixtureSummary.adapter}</span>
            <span><strong>Records Prepared:</strong> {fixtureSummary.records}</span>
            <span><strong>Watermark:</strong> {fixtureSummary.watermark}</span>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
            <button
              className="co-btn-secondary"
              type="button"
              disabled={busy || !connectorId}
              onClick={() => void createConfiguration()}
            >
              Create Configuration Draft
            </button>
            <button
              className="co-btn-secondary"
              type="button"
              disabled={busy || !configurationId}
              onClick={() => void testConfiguration()}
            >
              Test Configuration
            </button>
            <button
              className="co-btn-primary"
              type="button"
              disabled={busy || !configurationId}
              onClick={() => void publishConfiguration()}
            >
              Publish Tested Revision
            </button>
          </div>

          <details>
            <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 600, color: 'var(--co-brand-teal)' }}>
              Advanced Synthetic Fixture JSON (Optional Payload Editor)
            </summary>
            <p style={{ fontSize: 12, color: 'var(--co-ink-muted)', margin: '8px 0' }}>
              Ensure records include a permitted enrolment ID or mapped external learner ID, external event ID, revision, event kind, timestamp, and provenance.
            </p>
            <textarea
              className="p1-json-editor"
              rows={12}
              value={fixtureJson}
              onChange={e => setFixtureJson(e.target.value)}
              spellCheck={false}
              style={{ width: '100%' }}
            />
          </details>
        </section>
      </div>

      <RecordsCard
        eyebrow="CONNECTOR STATUS"
        title="Feed Health & Synchronization"
        rows={health}
        empty="No connector feed-health records are available."
      />
      <RecordsCard
        eyebrow="WATERMARKS"
        title="Synchronization Checkpoints"
        rows={checkpoints}
        empty="No saved synchronization checkpoints are available."
      />
      <RecordsCard
        eyebrow="VALIDATION EXCEPTIONS"
        title="Quarantined Records"
        rows={quarantine}
        empty="No quarantined records are currently held."
      />
      <RecordsCard
        eyebrow="ALERT DETECTION"
        title="Cohort Policy Evaluations"
        rows={policyRuns}
        empty="No policy evaluations have been recorded for this institution."
      />
      <RecordsCard
        eyebrow="SYNC AUDIT TRAIL"
        title="Connector Refresh Run History"
        rows={refreshRuns}
        empty="No connector refresh requests are recorded."
      />
    </div>
  )
}
