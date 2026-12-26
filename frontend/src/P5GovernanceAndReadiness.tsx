import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { formatDateTime, humanizeCode, shortHandle } from './ui/enterpriseModel'

type Data = Record<string, unknown>
type Request = (path: string, options?: RequestInit) => Promise<Data | null>

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

function dispositionLabel(value: unknown): { label: string; cls: string } {
  const s = String(value ?? 'open')
  if (s === 'approved') return { label: 'Approved', cls: 'co-pill-ok' }
  if (s === 'conditional') return { label: 'Conditional', cls: 'co-pill-warn' }
  return { label: 'Open — Pending Customer Targets', cls: 'co-pill-info' }
}

const ROLE_OPTIONS = [
  { value: 'auditor', label: 'Leadership / Auditor (Read-Only Oversight)' },
  { value: 'program_owner', label: 'Academic Manager (Programme Owner)' },
  { value: 'counselor', label: 'Academic Counsellor (Case Support)' },
  { value: 'technical_operator', label: 'Technical Operator (Diagnostics)' },
  { value: 'access_administrator', label: 'Access Administrator' },
  { value: 'configuration_administrator', label: 'Configuration Administrator' },
]

export default function P5GovernanceAndReadiness({
  institution,
  program,
  cohort,
  request,
  activeSection = 'all',
}: {
  institution: string
  program: string
  cohort: string
  request: Request
  activeSection?: 'access' | 'readiness' | 'all'
}) {
  const [mappings, setMappings] = useState<Data[]>([])
  const [events, setEvents] = useState<Data[]>([])
  const [readiness, setReadiness] = useState<Data | null>(null)
  const [eligibleStaff, setEligibleStaff] = useState<Array<{ user_id: string; subject: string }>>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  // IdP Group Mapping Draft Inputs
  const [issuer, setIssuer] = useState('http://localhost:8180/realms/cohortops')
  const [groupName, setGroupName] = useState('/program-owners')
  const [role, setRole] = useState('auditor')

  // Scoped Access Grant Preview & Creation (P1-GAP-004)
  const [grantUserId, setGrantUserId] = useState('')
  const [grantRole, setGrantRole] = useState('counselor')
  const [grantScopeLevel, setGrantScopeLevel] = useState<'program' | 'institution'>(program ? 'program' : 'institution')
  const [grantTeamId, setGrantTeamId] = useState('')
  const [grantReason, setGrantReason] = useState('')
  const [grantPreviewResult, setGrantPreviewResult] = useState<Data | null>(null)

  // Retention & Rollout Readiness
  const [ephemeralDays, setEphemeralDays] = useState(30)
  const [auditDays, setAuditDays] = useState(2555)
  const [disposition, setDisposition] = useState('open')
  const [dispositionNotes, setDispositionNotes] = useState('')

  const showAccess = activeSection === 'all' || activeSection === 'access'
  const showReadiness = activeSection === 'all' || activeSection === 'readiness'

  const loadGovernance = useCallback(async () => {
    if (!institution.trim()) return
    setLoading(true)
    setError('')
    try {
      const capParams = new URLSearchParams({ institution_id: institution, program_id: program })
      if (cohort.trim()) capParams.set('cohort_id', cohort.trim())

      const [mapRes, readyRes, capRes] = await Promise.allSettled([
        showAccess
          ? request(`/access/group-mappings?institution_id=${encodeURIComponent(institution)}`)
          : Promise.resolve(null),
        showReadiness
          ? request(`/readiness?institution_id=${encodeURIComponent(institution)}`)
          : Promise.resolve(null),
        showAccess && program.trim()
          ? request(`/team-capacity?${capParams}`)
          : Promise.resolve(null),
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
      if (capRes.status === 'fulfilled' && capRes.value) {
        const owners = asArray(capRes.value.eligible_owners)
        setEligibleStaff(
          owners
            .filter(o => typeof o.user_id === 'string')
            .map(o => ({ user_id: String(o.user_id), subject: String(o.subject ?? o.user_id) })),
        )
      } else {
        setEligibleStaff([])
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load access governance and readiness data.')
    } finally {
      setLoading(false)
    }
  }, [institution, program, cohort, showAccess, showReadiness, request])

  useEffect(() => {
    if (institution.trim()) {
      void loadGovernance()
    }
  }, [institution, loadGovernance])

  useEffect(() => {
    if (!program.trim() && grantScopeLevel === 'program') {
      setGrantScopeLevel('institution')
    }
  }, [program, grantScopeLevel])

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
      setNotice('SSO group mapping draft created.')
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to create group mapping draft.')
    } finally {
      setLoading(false)
    }
  }

  async function actMapping(mapping: Data, verb: 'preview' | 'publish' | 'revoke') {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/access/group-mappings/${String(mapping.id ?? '')}/${verb}`, {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          expected_revision: Number(mapping.revision ?? 1),
          reason: `Operator executed ${verb}`,
        }),
      })
      setNotice(`SSO group mapping ${verb} completed.`)
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : `Unable to ${verb} group mapping.`)
    } finally {
      setLoading(false)
    }
  }

  async function handleGrantAction(mode: 'preview' | 'create') {
    if (!grantUserId.trim()) {
      setError('Select a staff user or enter a target User ID before previewing or granting access.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const payload = {
        institution_id: institution,
        user_id: grantUserId.trim(),
        role: grantRole,
        program_id: grantScopeLevel === 'program' && program.trim() ? program.trim() : null,
        cohort_id: grantScopeLevel === 'program' && cohort.trim() ? cohort.trim() : null,
        team_id: grantTeamId.trim() || null,
        reason: grantReason.trim() || 'Scoped delegation via People & SSO Access UI',
      }
      if (mode === 'preview') {
        const res = await request('/access-grants/preview', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        setGrantPreviewResult(res)
        setNotice('Access grant impact preview loaded.')
      } else {
        const res = await request('/access-grants', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        setGrantPreviewResult(null)
        setNotice(`Scoped access grant ${shortHandle(res?.id, 'GRN')} created cleanly.`)
        await loadGovernance()
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : `Access grant ${mode} failed (requires Access Administrator role).`)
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
      setNotice('Retention dry-run completed; statutory audit ledgers preserved.')
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to execute retention check.')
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
      setNotice(`Rollout disposition updated: ${humanizeCode(disposition)}.`)
      await loadGovernance()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to update rollout disposition.')
    } finally {
      setLoading(false)
    }
  }

  const latestByType = (readiness?.latest_by_type ?? {}) as Data
  const dispBadge = dispositionLabel(readiness?.rollout_disposition ?? 'open')

  return (
    <div className="co-stack">
      {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
      {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

      {showAccess && (
        <>
          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">IDENTITY &amp; SINGLE SIGN-ON GOVERNANCE</span>
                <h2>SSO Group-to-Role Mappings</h2>
                <p className="co-page-subtitle">
                  Map institutional OIDC Identity Provider groups to non-escalating CohortOps roles under audit revision control.
                </p>
              </div>
              <button
                className="co-btn-secondary"
                type="button"
                disabled={loading || !institution}
                onClick={() => void loadGovernance()}
              >
                Refresh Access Data
              </button>
            </div>

            <form onSubmit={e => void createMappingDraft(e)}>
              <div className="co-action-strip">
                <label className="co-field-inline" style={{ flex: '1 1 260px' }}>
                  <span>OIDC Issuer URL</span>
                  <input required value={issuer} onChange={e => setIssuer(e.target.value)} />
                </label>
                <label className="co-field-inline" style={{ flex: '1 1 180px' }}>
                  <span>IdP Group Path / Name</span>
                  <input required value={groupName} onChange={e => setGroupName(e.target.value)} />
                </label>
                <label className="co-field-inline" style={{ minWidth: 220 }}>
                  <span>Target Role (Non-Escalating)</span>
                  <select value={role} onChange={e => setRole(e.target.value)}>
                    <option value="auditor">Auditor / Institutional Leadership</option>
                    <option value="program_owner">Academic Manager (Programme Owner)</option>
                    <option value="counselor">Academic Counsellor</option>
                    <option value="technical_operator">Technical Operator</option>
                  </select>
                </label>
                <button className="co-btn-primary" type="submit" disabled={loading || !institution}>
                  + Create Mapping Draft
                </button>
              </div>
            </form>

            <div className="p1-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>IdP Group</th>
                    <th>Role &amp; Scope</th>
                    <th>Status</th>
                    <th>Revision</th>
                    <th>Lifecycle Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {mappings.length ? (
                    mappings.map((m, idx) => (
                      <tr key={idx}>
                        <td><strong>{String(m.group_name ?? '—')}</strong></td>
                        <td>
                          {humanizeCode(m.role)} · {m.program_id ? shortHandle(m.program_id, 'PRG') : 'All programmes'}
                        </td>
                        <td>
                          <span className={`co-pill ${m.status === 'published' ? 'co-pill-ok' : m.status === 'revoked' ? 'co-pill-danger' : 'co-pill-warn'}`}>
                            {humanizeCode(m.status)}
                          </span>
                        </td>
                        <td>Rev #{String(m.revision ?? 1)}</td>
                        <td>
                          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                            {m.status === 'draft' && (
                              <>
                                <button className="co-btn-secondary" type="button" disabled={loading} onClick={() => void actMapping(m, 'preview')}>
                                  Preview
                                </button>
                                <button className="co-btn-primary" type="button" disabled={loading} onClick={() => void actMapping(m, 'publish')}>
                                  Publish
                                </button>
                              </>
                            )}
                            {m.status !== 'revoked' && (
                              <button className="co-btn-secondary" type="button" disabled={loading} onClick={() => void actMapping(m, 'revoke')}>
                                Revoke
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={5}>
                        No SSO group mappings configured yet (or restricted to Access Administrator / Auditor roles).
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {events.length > 0 && (
              <p style={{ marginTop: 10, fontSize: 12, color: 'var(--co-ink-muted)' }}>
                Immutable mapping audit events recorded: {events.length}
              </p>
            )}
          </section>

          {/* Direct User Access Grants (P1-GAP-004 Preview + Grant Delegation) */}
          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">DIRECT SCOPED ACCESS DELEGATION</span>
                <h2>User Access Grants (Preview &amp; Assign)</h2>
                <p className="co-page-subtitle">
                  Preview resulting permissions and issue audited, non-self-escalating access grants within authorized institutional scope.
                </p>
              </div>
              <span className="co-pill co-pill-neutral">Access Administrator Only</span>
            </div>

            <div className="co-action-strip">
              {eligibleStaff.length > 0 && (
                <label className="co-field-inline" style={{ minWidth: 210 }}>
                  <span>Select Known Staff</span>
                  <select
                    value={eligibleStaff.some(s => s.user_id === grantUserId) ? grantUserId : ''}
                    onChange={e => setGrantUserId(e.target.value)}
                  >
                    <option value="">Choose staff user…</option>
                    {eligibleStaff.map(s => (
                      <option key={s.user_id} value={s.user_id}>
                        {s.subject} ({shortHandle(s.user_id, 'USR')})
                      </option>
                    ))}
                  </select>
                </label>
              )}

              <label className="co-field-inline" style={{ flex: '1 1 220px' }}>
                <span>Target User Subject ID</span>
                <input
                  value={grantUserId}
                  onChange={e => setGrantUserId(e.target.value)}
                  placeholder="Keycloak user UUID"
                />
              </label>

              <label className="co-field-inline" style={{ minWidth: 230 }}>
                <span>Delegated Role</span>
                <select value={grantRole} onChange={e => setGrantRole(e.target.value)}>
                  {ROLE_OPTIONS.map(r => (
                    <option key={r.value} value={r.value}>{r.label}</option>
                  ))}
                </select>
              </label>

              <label className="co-field-inline" style={{ minWidth: 190 }}>
                <span>Scope Boundary</span>
                <select
                  value={grantScopeLevel}
                  onChange={e => setGrantScopeLevel(e.target.value as 'program' | 'institution')}
                >
                  <option value="program" disabled={!program}>Selected Programme / Cohort</option>
                  <option value="institution">Institution-Wide</option>
                </select>
              </label>

              <label className="co-field-inline" style={{ minWidth: 160 }}>
                <span>Team Handle (optional)</span>
                <input
                  value={grantTeamId}
                  onChange={e => setGrantTeamId(e.target.value)}
                  placeholder="demo-success-team"
                />
              </label>

              <label className="co-field-inline" style={{ flex: '1 1 220px' }}>
                <span>Justification / Audit Reason</span>
                <input
                  value={grantReason}
                  onChange={e => setGrantReason(e.target.value)}
                  placeholder="Term assignment delegation"
                />
              </label>
            </div>

            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
              <button
                className="co-btn-secondary"
                type="button"
                disabled={loading || !institution}
                onClick={() => void handleGrantAction('preview')}
              >
                Preview Effective Grants
              </button>
              <button
                className="co-btn-primary"
                type="button"
                disabled={loading || !institution}
                onClick={() => void handleGrantAction('create')}
              >
                Grant Scoped Access
              </button>
              <span style={{ fontSize: 12, color: 'var(--co-ink-muted)' }}>
                Use Preview first to verify no unintended cross-programme escalation occurs before issuing a grant.
              </span>
            </div>

            {grantPreviewResult && (
              <div className="co-attention-card" style={{ marginTop: 14 }}>
                <div className="co-card-head" style={{ marginBottom: 8 }}>
                  <div>
                    <span className="co-page-eyebrow">PREVIEW IMPACT</span>
                    <h4>Effective Grants After Delegation</h4>
                  </div>
                  <button className="co-btn-secondary" type="button" onClick={() => setGrantPreviewResult(null)}>
                    Dismiss
                  </button>
                </div>
                <div className="co-meta-strip">
                  <span><strong>User:</strong> <span className="co-handle">{shortHandle(grantPreviewResult.user_id, 'USR')}</span></span>
                  <span><strong>Existing Grants:</strong> {asArray(grantPreviewResult.existing_grants).length}</span>
                  <span><strong>Resulting Grants:</strong> {asArray(grantPreviewResult.resulting_grants ?? grantPreviewResult.grants).length}</span>
                </div>
                <div className="co-checklist">
                  {asArray(grantPreviewResult.resulting_grants ?? grantPreviewResult.grants).map((g, i) => (
                    <div key={i} className="co-checklist-row">
                      <span>
                        <strong>{humanizeCode(g.role)}</strong> ·{' '}
                        {g.program_id ? shortHandle(g.program_id, 'PRG') : 'Institution-wide'}
                      </span>
                      <span className="co-pill co-pill-ok">{humanizeCode(g.status ?? 'active')}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        </>
      )}

      {showReadiness && (
        <section className="co-card">
          <div className="co-card-head">
            <div>
              <span className="co-page-eyebrow">ENTERPRISE OPERATIONAL READINESS</span>
              <h2>Retention Policy &amp; Rollout Qualification</h2>
              <p className="co-page-subtitle">
                Production go-live remains gated until customer-approved SLO targets, recovery drills, and retention dry-runs are signed off.
              </p>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className={`co-pill ${dispBadge.cls}`}>{dispBadge.label}</span>
              <button
                className="co-btn-secondary"
                type="button"
                disabled={loading || !institution}
                onClick={() => void loadGovernance()}
              >
                Refresh Status
              </button>
            </div>
          </div>

          <div className="co-kpi-grid">
            <div className="co-kpi-card">
              <span className="co-kpi-label">Rollout Disposition</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {humanizeCode(readiness?.rollout_disposition ?? 'open')}
              </strong>
              <span className="co-kpi-foot">Accountable institutional sign-off gate</span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Customer Targets Approved</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {readiness?.targets_customer_approved ? 'Approved' : 'Pending Customer'}
              </strong>
              <span className="co-kpi-foot">Required prior to live rollout</span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Latest Load Benchmark</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {humanizeCode((latestByType.load_benchmark as Data | undefined)?.status ?? 'Not recorded')}
              </strong>
              <span className="co-kpi-foot">
                {latestByType.load_benchmark ? formatDateTime((latestByType.load_benchmark as Data).recorded_at) : 'Evidence slot'}
              </span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Latest Restore Drill</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {humanizeCode((latestByType.restore_drill as Data | undefined)?.status ?? 'Not recorded')}
              </strong>
              <span className="co-kpi-foot">Disaster recovery qualification</span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Latest Retention Run</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {humanizeCode((latestByType.retention_run as Data | undefined)?.status ?? 'Not recorded')}
              </strong>
              <span className="co-kpi-foot">Statutory ledger protection check</span>
            </div>
          </div>

          <div className="co-sub-two">
            <article className="co-attention-card">
              <div className="co-card-head" style={{ marginBottom: 10 }}>
                <div>
                  <span className="co-page-eyebrow">DATA LIFECYCLE CONTROLS</span>
                  <h3>Retention Policy &amp; Evaluation</h3>
                </div>
              </div>
              <form onSubmit={e => void saveRetention(e)} style={{ display: 'grid', gap: 12 }}>
                <label className="co-field-inline">
                  <span>Ephemeral Idempotency Cache Window (days)</span>
                  <input
                    type="number"
                    min={1}
                    value={ephemeralDays}
                    onChange={e => setEphemeralDays(Number(e.target.value))}
                  />
                </label>
                <label className="co-field-inline">
                  <span>Statutory Audit Ledger Retention (days, minimum 365)</span>
                  <input
                    type="number"
                    min={365}
                    value={auditDays}
                    onChange={e => setAuditDays(Number(e.target.value))}
                  />
                </label>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button className="co-btn-secondary" type="submit" disabled={loading || !institution}>
                    Save Retention Policy
                  </button>
                  <button
                    className="co-btn-primary"
                    type="button"
                    disabled={loading || !institution}
                    onClick={() => void runRetentionDryRun()}
                  >
                    Run Retention Dry-Run
                  </button>
                </div>
              </form>
            </article>

            <article className="co-attention-card">
              <div className="co-card-head" style={{ marginBottom: 10 }}>
                <div>
                  <span className="co-page-eyebrow">GO-LIVE SIGN-OFF</span>
                  <h3>Accountable Rollout Disposition</h3>
                </div>
              </div>
              <form onSubmit={e => void saveDisposition(e)} style={{ display: 'grid', gap: 12 }}>
                <label className="co-field-inline">
                  <span>Disposition Status</span>
                  <select value={disposition} onChange={e => setDisposition(e.target.value)}>
                    <option value="open">Open — Qualification In Progress</option>
                    <option value="conditional">Conditional — Restricted Staging</option>
                    <option value="approved">Approved (Requires Customer Targets + Proof)</option>
                  </select>
                </label>
                <label className="co-field-inline">
                  <span>Disposition Notes</span>
                  <input
                    value={dispositionNotes}
                    onChange={e => setDispositionNotes(e.target.value)}
                    placeholder="Customer SLA targets pending sign-off"
                  />
                </label>
                <div>
                  <button className="co-btn-primary" type="submit" disabled={loading || !institution}>
                    Record Rollout Disposition
                  </button>
                </div>
              </form>
            </article>
          </div>
        </section>
      )}
    </div>
  )
}
