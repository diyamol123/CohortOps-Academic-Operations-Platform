import { useCallback, useEffect, useState } from 'react'
import { getFreshAccessToken } from './keycloak'

type Row = Record<string, unknown>
type ListResponse = { items?: Row[]; count?: number }
type MonitoringData = {
  health: ListResponse
  checkpoints: ListResponse
  quarantine: ListResponse
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function RecordsTable({
  title,
  rows,
  empty,
}: {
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
            <thead>
              <tr>{columns.map(key => (
                <th key={key}>{key.replaceAll('_', ' ')}</th>
              ))}</tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={String(row.id ?? row.connector_id ?? index)}>
                  {columns.map(key => (
                    <td key={key}>{display(row[key])}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="p1-muted">{empty}</p>}
    </section>
  )
}

export default function P2Monitoring({ institution }: { institution: string }) {
  const [data, setData] = useState<MonitoringData | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [lastLoaded, setLastLoaded] = useState('')

  const load = useCallback(async () => {
    if (!institution) {
      setError('Select an authorized institution first.')
      return
    }

    setLoading(true)
    setError('')

    try {
      const token = await getFreshAccessToken()
      const params = new URLSearchParams({ institution_id: institution })
      const headers = {
        Authorization: `Bearer ${token}`,
        'X-Request-ID': crypto.randomUUID(),
      }

      const get = async (endpoint: string): Promise<ListResponse> => {
        const response = await fetch(
          `/api/v1/connector-monitoring/${endpoint}?${params}`,
          { headers },
        )
        const body = await response.json().catch(() => null) as
          (ListResponse & { detail?: unknown }) | null

        if (!response.ok) {
          throw new Error(
            `HTTP ${response.status}: ${display(body?.detail ?? 'Request failed')}`,
          )
        }
        return body ?? { items: [] }
      }

      const [health, checkpoints, quarantine] = await Promise.all([
        get('health'),
        get('checkpoints'),
        get('quarantine'),
      ])

      setData({ health, checkpoints, quarantine })
      setLastLoaded(new Date().toLocaleString())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load monitoring data.')
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [institution])

  useEffect(() => {
    void Promise.resolve().then(load)
  }, [load])

  const healthRows = data?.health.items ?? []
  const checkpointRows = data?.checkpoints.items ?? []
  const quarantineRows = data?.quarantine.items ?? []

  const freshCount = healthRows.filter(row => row.status === 'fresh').length
  const staleCount = healthRows.filter(row => row.status === 'stale').length

  return (
    <div className="p2-monitoring">
      <section className="p1-panel">
        <div className="p1-heading">
          <div>
            <span className="p1-kicker">PHASE P2 · CONNECTED ACADEMIC MONITORING</span>
            <h2>Connector monitoring</h2>
            <p className="p1-muted">
              Institution-scoped source freshness, synchronization checkpoints
              and quarantined records.
            </p>
          </div>
          <button
            className="p1-primary"
            type="button"
            onClick={() => void load()}
            disabled={loading || !institution}
          >
            {loading ? 'Loading…' : 'Refresh monitoring'}
          </button>
        </div>

        {error && <div className="p1-error" role="alert">{error}</div>}

        <div className="p2-metrics">
          <div className="p1-metric">
            <span>Connectors monitored</span>
            <strong>{healthRows.length}</strong>
          </div>
          <div className="p1-metric">
            <span>Fresh feeds</span>
            <strong>{freshCount}</strong>
          </div>
          <div className="p1-metric">
            <span>Stale feeds</span>
            <strong>{staleCount}</strong>
          </div>
          <div className="p1-metric">
            <span>Quarantined records</span>
            <strong>{quarantineRows.length}</strong>
          </div>
        </div>

        <p className="p1-muted">
          {lastLoaded ? `Last loaded: ${lastLoaded}` : 'Monitoring data not loaded yet.'}
        </p>
        <p className="p1-muted">
          Freshness is reported by the backend. This screen does not trigger
          synchronization or replay quarantined records.
        </p>
      </section>

      <RecordsTable
        title="Feed health and synchronization"
        rows={healthRows}
        empty="No connector feed-health records are available."
      />

      <RecordsTable
        title="Synchronization checkpoints"
        rows={checkpointRows}
        empty="No saved synchronization checkpoints are available."
      />

      <RecordsTable
        title="Quarantine review"
        rows={quarantineRows}
        empty="No quarantined records are available."
      />
    </div>
  )
}
