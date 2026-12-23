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

export default function P5GovernanceAndReadiness({
  institution,
  program,
  cohort,
  request,
}: {
  institution: string
  program: string
  cohort: string
  request: Request
}) {
  const [mappings, setMappings] = useState<Data[]>([])
  const [events, setEvents] = useState<Data[]>([])
  const [readiness, setReadiness] = useState<Data | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [issuer, setIssuer] = useState('http://localhost:8180/realms/cohortops')
  const [groupName, setGroupName] = useState('/program-owners')
  const [role, setRole] = useState('auditor')
  const [ephemeralDays, setEphemeralDays] = useState(30)
  const [auditDays, setAuditDays] = useState(2555)
  const [disposition, setDisposition] = useState('open')
  const [dispositionNotes, setDispositionNotes] = useState('')

  const loadGovernance = useCallback(async () => {
    if (!institution.trim()) return
    setLoading(true)
    setError('')
    try {
      const [mapRes, readyRes] = await Promise.allSettled([
        request(`/access/group-mappings?institution_id=${encodeURIComponent(institution)}`),
        request(`/readiness?institution_id=${encodeURIComponent(institution)}`),
      ])
      if (mapRes.status === 'fulfilled' && mapRes.value) {
        setMappings(asArray(mapRes.value.mappings))
        setEvents(asArray(mapRes.value.events))
      }
      if (readyRes.status === 'fulfilled' && readyRes.value) {
        setReadiness(readyRes.value)
        if (readyRes.value.rollout_disposition) {
          setDisposition(String(readyRes.value.rollout_disposition))
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load P5 governance data.')
    } finally {
      setLoading(false)
    }
  }, [institution, request])

  useEffect(() => {
    if (institution.trim()) {
      void loadGovernance()
    }
  }, [institution, loadGovernance])

  async function createMappingDraft(event: FormEvent) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request('/access/group-mappings', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          issuer: issuer.trim(),
          group_name: groupName.trim(),
          role,
          program_id: program || null,
          cohort_id: cohort || null,
          reason: 'Configured via Admin Governance UI',
        }),
      })
      setNotice('IdP group mapping draft created.')
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to create mapping draft.')
    } finally {
      setLoading(false)
    }
  }

  async function actMapping(mapping: Data, verb: 'preview' | 'publish' | 'revoke') {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/access/group-mappings/${show(mapping.id)}/${verb}`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          expected_revision: Number(mapping.revision ?? 1),
          reason: `Operator executed ${verb}`,
        }),
      })
      setNotice(`IdP group mapping ${verb} completed.`)
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : `Unable to ${verb} mapping.`)
    } finally {
      setLoading(false)
    }
  }

  async function saveRetention(event: FormEvent) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request('/readiness/retention-policy', {
        method: 'PUT',
        body: JSON.stringify({
          institution_id: institution,
          ephemeral_idempotency_days: Number(ephemeralDays),
          audit_ledger_retention_days: Number(auditDays),
          targets_customer_approved: false,
        }),
      })
      setNotice('Retention policy updated.')
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to update retention policy.')
    } finally {
      setLoading(false)
    }
  }

  async function runRetentionDryRun() {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request('/readiness/retention-runs', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          dry_run: true,
        }),
      })
      setNotice('Retention dry-run completed; statutory ledgers untouched.')
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to run retention check.')
    } finally {
      setLoading(false)
    }
  }

  async function saveDisposition(event: FormEvent) {
    event.preventDefault()
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request('/readiness/rollout-disposition', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          disposition,
          targets_customer_approved: Boolean(readiness?.targets_customer_approved),
          notes: dispositionNotes.trim() || null,
        }),
      })
      setNotice(`Rollout disposition recorded: ${disposition}`)
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to set rollout disposition.')
    } finally {
      setLoading(false)
    }
  }

  const latestByType = (readiness?.latest_by_type ?? {}) as Data

  return (
    <div className="p5-governance">
      <section className="p1-panel">
        <div className="p1-heading">
          <div>
            <span className="p1-kicker">AD-01 · IDP GROUP MAPPING LIFECYCLE</span>
            <h2>Issuer-Scoped Role Delegation</h2>
          </div>
          <button className="p1-secondary" type="button" disabled={loading || !institution} onClick={() => void loadGovernance()}>
            Refresh governance
          </button>
        </div>

        {error && <div className="p1-error" role="alert">{error}</div>}
        {notice && <div className="p1-notice" role="status">{notice}</div>}

        <form className="p1-inline" onSubmit={e => void createMappingDraft(e)}>
          <label>
            OIDC Issuer
            <input required value={issuer} onChange={e => setIssuer(e.target.value)} />
          </label>
          <label>
            IdP Group Name
            <input required value={groupName} onChange={e => setGroupName(e.target.value)} />
          </label>
          <label>
            Role (non-escalating)
            <select value={role} onChange={e => setRole(e.target.value)}>
              <option value="auditor">auditor</option>
              <option value="program_owner">program_owner</option>
              <option value="counselor">counselor</option>
              <option value="technical_operator">technical_operator</option>
            </select>
          </label>
          <button className="p1-primary" disabled={loading || !institution}>Create mapping draft</button>
        </form>

        <div className="p1-table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Group</th>
                <th>Role / Scope</th>
                <th>Status</th>
                <th>Rev</th>
                <th>Lifecycle Actions</th>
              </tr>
            </thead>
            <tbody>
              {mappings.length ? (
                mappings.map((m, idx) => (
                  <tr key={idx}>
                    <td>{show(m.group_name)}</td>
                    <td>{show(m.role)} · {m.program_id ? show(m.program_id) : 'All programs'}</td>
                    <td><span className={`p3-badge ${m.status === 'published' ? 'ok' : 'warn'}`}>{show(m.status)}</span></td>
                    <td>{show(m.revision)}</td>
                    <td>
                      <div className="p1-actions">
                        {m.status === 'draft' && (
                          <>
                            <button className="p1-secondary" type="button" disabled={loading} onClick={() => void actMapping(m, 'preview')}>
                              Preview
                            </button>
                            <button className="p1-primary" type="button" disabled={loading} onClick={() => void actMapping(m, 'publish')}>
                              Publish
                            </button>
                          </>
                        )}
                        {m.status !== 'revoked' && (
                          <button className="p1-secondary" type="button" disabled={loading} onClick={() => void actMapping(m, 'revoke')}>
                            Revoke
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr><td colSpan={5}>No IdP group mappings configured (or requires access_administrator/auditor).</td></tr>
              )}
            </tbody>
          </table>
        </div>

        {events.length > 0 && (
          <p className="p1-muted" style={{ marginTop: 8 }}>
            Immutable mapping audit events recorded: {events.length}
          </p>
        )}
      </section>

      <section className="p1-panel">
        <span className="p1-kicker">V-05.3 · OPERATIONAL READINESS, RETENTION &amp; ROLLOUT DISPOSITION</span>
        <h2>Enterprise Rollout Qualification</h2>

        <div className="p1-metrics">
          <div className="p1-metric">
            <span>Rollout Disposition</span>
            <strong>{show(readiness?.rollout_disposition ?? 'open')}</strong>
          </div>
          <div className="p1-metric">
            <span>Customer Targets Approved</span>
            <strong>{readiness?.targets_customer_approved ? 'Yes' : 'No (Pending Customer)'}</strong>
          </div>
          <div className="p1-metric">
            <span>Latest Load Benchmark</span>
            <strong>{show((latestByType.load_benchmark as Data | undefined)?.status ?? 'Not recorded')}</strong>
          </div>
          <div className="p1-metric">
            <span>Latest Restore Drill</span>
            <strong>{show((latestByType.restore_drill as Data | undefined)?.status ?? 'Not recorded')}</strong>
          </div>
          <div className="p1-metric">
            <span>Latest Retention Run</span>
            <strong>{show((latestByType.retention_run as Data | undefined)?.status ?? 'Not recorded')}</strong>
          </div>
        </div>

        <div className="p1-two">
          <article className="p3-card">
            <h4>Retention Policy &amp; Evaluation</h4>
            <form className="p1-form" onSubmit={e => void saveRetention(e)}>
              <label>
                Ephemeral idempotency cache (days)
                <input type="number" min={1} value={ephemeralDays} onChange={e => setEphemeralDays(Number(e.target.value))} />
              </label>
              <label>
                Statutory audit ledger retention (days ≥ 365)
                <input type="number" min={365} value={auditDays} onChange={e => setAuditDays(Number(e.target.value))} />
              </label>
              <div className="p1-actions">
                <button className="p1-secondary" disabled={loading || !institution}>Save policy</button>
                <button className="p1-primary" type="button" disabled={loading || !institution} onClick={() => void runRetentionDryRun()}>
                  Run Retention Dry-Run
                </button>
              </div>
            </form>
          </article>

          <article className="p3-card">
            <h4>Accountable Rollout Disposition</h4>
            <form className="p1-form" onSubmit={e => void saveDisposition(e)}>
              <label>
                Disposition status
                <select value={disposition} onChange={e => setDisposition(e.target.value)}>
                  <option value="open">open</option>
                  <option value="conditional">conditional</option>
                  <option value="approved">approved (requires customer targets + proof)</option>
                </select>
              </label>
              <label>
                Disposition notes
                <input value={dispositionNotes} onChange={e => setDispositionNotes(e.target.value)} placeholder="Customer SLA targets pending sign-off" />
              </label>
              <button className="p1-primary" disabled={loading || !institution}>Record Disposition</button>
            </form>
          </article>
        </div>
      </section>
    </div>
  )
}
