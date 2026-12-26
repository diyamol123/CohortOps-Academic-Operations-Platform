import { useCallback, useEffect, useState } from 'react'
import { formatDateTime, humanizeCode, shortHandle } from './ui/enterpriseModel'

type Data = Record<string, unknown>
type Request = (path: string, options?: RequestInit) => Promise<Data | null>

type Configuration = {
  id: string
  kind: string
  current_revision: number
  published_revision: number | null
  created_at: string
  updated_at: string
}

type Revision = {
  revision: number
  status: string
  content: Data
  content_hash: string
  has_credential_binding?: boolean
  tested_at: string | null
  tested_by: string | null
  test_result: Data | null
  created_at: string
  created_by: string
}

type Event = {
  revision: number
  actor_id: string
  action: string
  correlation_id: string
  decision_at: string
}

const CAPABILITY_OPTIONS = [
  { key: 'cohort_investigation', label: 'Cohort Investigation' },
  { key: 'learner_case_preparation', label: 'Learner Case Brief Preparation' },
  { key: 'outcome_review', label: 'Outcome Window Summary Review' },
]

const DATA_CATEGORY_OPTIONS = [
  { key: 'cohort_metrics', label: 'Cohort Metrics' },
  { key: 'cohort_membership', label: 'Cohort Membership' },
  { key: 'activity_timeline', label: 'Learning Activity Timeline' },
  { key: 'redacted_notes', label: 'Redacted Case Notes' },
  { key: 'case_history', label: 'Support Case History' },
  { key: 'intervention_outcomes', label: 'Intervention & Outcome Aggregates' },
]

const PROVIDER_PRESETS = [
  { value: 'unconfigured', label: 'Unconfigured (Deterministic Fallback Only)' },
  { value: 'verification-mock', label: 'Verification Mock Provider (Local Testing)' },
  { value: 'gemini', label: 'Google Gemini' },
]

const defaultProfile = (programId: string): Data => ({
  provider: 'unconfigured',
  deployment: 'unconfigured',
  enabled: false,
  allowed_capabilities: [
    'cohort_investigation',
    'learner_case_preparation',
    'outcome_review',
  ],
  program_scope: programId,
  data_categories: [
    'cohort_metrics',
    'cohort_membership',
    'activity_timeline',
    'redacted_notes',
    'case_history',
    'intervention_outcomes',
  ],
  timeout_seconds: 10,
  max_tool_calls: 3,
  max_context_items: 25,
})

const defaultOutreachProfile = (programId: string): Data => ({
  channel: 'synthetic_outreach',
  adapter: 'synthetic_controlled',
  approved_sender: 'advising-ops@cohortops.example',
  program_scope: programId,
  consent_policy: 'required',
  template_version: 'p4-v1',
  allowed_test_destinations: ['*@cohortops.example', 'synthetic:*'],
  playbooks: {
    missed_milestone_check_in: {
      title: 'Missed Milestone Check-In',
      intervention_type: 'academic_follow_up',
      requires_consent: true,
      follow_up_days: 3,
      message_template: 'Check in on upcoming milestone support options.',
    },
    counselor_follow_up: {
      title: 'Counselor Assignment Check-In',
      intervention_type: 'counselor_review',
      requires_consent: false,
      follow_up_days: 2,
      message_template: 'Assigned counselor will review open milestones.',
    },
  },
  escalation_policy: {
    overdue_threshold_hours: 24,
    max_active_cases_per_counselor: 10,
    eligible_teams: ['ops-alpha', 'ops-beta'],
    auto_escalation_enabled: false,
  },
  enabled: false,
})

function parseJsonSafe(raw: string): { ok: true; obj: Data } | { ok: false; err: string } {
  try {
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, err: 'Configuration must be a JSON object.' }
    }
    return { ok: true, obj: parsed as Data }
  } catch (e) {
    return { ok: false, err: e instanceof Error ? e.message : 'Invalid JSON syntax.' }
  }
}

export default function P3AdminConfiguration({
  institution,
  program,
  request,
}: {
  institution: string
  program: string
  request: Request
}) {
  const [items, setItems] = useState<Configuration[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [revisions, setRevisions] = useState<Revision[]>([])
  const [events, setEvents] = useState<Event[]>([])
  const [content, setContent] = useState('{}')
  const [credentialBinding, setCredentialBinding] = useState('')
  const [hasStoredBinding, setHasStoredBinding] = useState(false)
  const [preserveBinding, setPreserveBinding] = useState(true)
  const [revocationReason, setRevocationReason] = useState('')
  const [targetRevision, setTargetRevision] = useState('1')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const selected = items.find(item => item.id === selectedId)
  const parsedState = parseJsonSafe(content)

  const patchContent = (updater: (draft: Data) => Data) => {
    const parsed = parseJsonSafe(content)
    if (!parsed.ok) return
    const next = updater({ ...parsed.obj })
    setContent(JSON.stringify(next, null, 2))
  }

  const loadHistory = useCallback(async (id: string) => {
    const [revisionResult, eventResult] = await Promise.all([
      request(`/configurations/${id}/revisions`),
      request(`/configurations/${id}/events`),
    ])

    const nextRevisions = Array.isArray(revisionResult?.items)
      ? revisionResult.items as Revision[]
      : []
    const nextEvents = Array.isArray(eventResult?.items)
      ? eventResult.items as Event[]
      : []

    setRevisions(nextRevisions)
    setEvents(nextEvents)

    const current = nextRevisions[0]

    if (current) {
      setContent(JSON.stringify(current.content, null, 2))
      setCredentialBinding('')
      const stored = Boolean(current.has_credential_binding)
      setHasStoredBinding(stored)
      setPreserveBinding(stored)
    }
  }, [request])

  const loadConfigurations = useCallback(async (selectId = '') => {
    if (!institution || !program) return

    const result = await request(
      `/configurations?institution_id=${encodeURIComponent(institution)}&program_id=${encodeURIComponent(program)}`,
    )
    const next = Array.isArray(result?.items)
      ? (result.items as Configuration[]).filter(
          item => item.kind === 'model' || item.kind === 'outreach',
        )
      : []

    setItems(next)

    const nextId = next.some(item => item.id === selectId)
      ? selectId
      : next[0]?.id ?? ''

    setSelectedId(nextId)

    if (nextId) {
      await loadHistory(nextId)
    } else {
      setRevisions([])
      setEvents([])
      setHasStoredBinding(false)
      setPreserveBinding(false)
      setContent(JSON.stringify(defaultProfile(program), null, 2))
    }
  }, [institution, program, loadHistory, request])

  useEffect(() => {
    let active = true

    async function load() {
      setLoading(true)
      setError('')
      try {
        await loadConfigurations('')
      } catch (e) {
        if (active) {
          setError(e instanceof Error ? e.message : 'Unable to load configurations.')
        }
      } finally {
        if (active) setLoading(false)
      }
    }

    void load()
    return () => { active = false }
  }, [loadConfigurations])

  async function perform(action: () => Promise<void>, success: string) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await action()
      setNotice(success)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Configuration request failed.')
    } finally {
      setLoading(false)
    }
  }

  async function createProfile(kind: 'model' | 'outreach' = 'model') {
    await perform(async () => {
      const result = await request('/configurations', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution,
          program_id: program,
          kind,
          content:
            kind === 'outreach'
              ? defaultOutreachProfile(program)
              : defaultProfile(program),
        }),
      })

      const id = typeof result?.id === 'string' ? result.id : ''
      await loadConfigurations(id)
    }, `New disabled ${kind === 'outreach' ? 'outreach channel' : 'AI model'} policy created.`)
  }

  async function saveDraft() {
    if (!selected) return

    await perform(async () => {
      const parsed = JSON.parse(content) as Data
      const enteredBinding = credentialBinding.trim()
      await request(`/configurations/${selected.id}/draft`, {
        method: 'PATCH',
        body: JSON.stringify({
          expected_revision: selected.current_revision,
          content: parsed,
          credential_binding: enteredBinding || null,
          preserve_credential_binding: hasStoredBinding && preserveBinding && !enteredBinding,
        }),
      })

      await loadConfigurations(selected.id)
    }, 'Draft saved as a new configuration revision.')
  }

  async function testProfile() {
    if (!selected) return

    await perform(async () => {
      await request(`/configurations/${selected.id}/test`, {
        method: 'POST',
        body: JSON.stringify({
          expected_revision: selected.current_revision,
        }),
      })
      await loadConfigurations(selected.id)
    }, 'Policy validation test completed. Review test result below.')
  }

  async function approveProfile() {
    if (!selected) return

    await perform(async () => {
      await request(
        `/configurations/${selected.id}/provider-approval`,
        {
          method: 'POST',
          body: JSON.stringify({
            expected_revision: selected.current_revision,
          }),
        },
      )
      await loadConfigurations(selected.id)
    }, 'AI provider approval recorded for tested revision.')
  }

  async function revokeProvider() {
    if (!selected) return
    const reasonText = revocationReason.trim() || 'Provider disabled by configuration administrator.'

    await perform(async () => {
      await request(
        `/configurations/${selected.id}/provider-revocation`,
        {
          method: 'POST',
          body: JSON.stringify({
            expected_revision: selected.current_revision,
            reason: reasonText,
          }),
        },
      )
      setRevocationReason('')
      await loadConfigurations(selected.id)
    }, 'Provider approval revoked immediately.')
  }

  async function publishProfile() {
    if (!selected) return

    await perform(async () => {
      await request(`/configurations/${selected.id}/publish`, {
        method: 'POST',
        body: JSON.stringify({
          expected_revision: selected.current_revision,
        }),
      })
      await loadConfigurations(selected.id)
    }, 'Tested policy revision published cleanly.')
  }

  async function rollbackProfile() {
    if (!selected) return

    const target = Number(targetRevision)
    if (!Number.isInteger(target) || target < 1) {
      setError('Enter a valid target revision number.')
      return
    }

    await perform(async () => {
      await request(`/configurations/${selected.id}/rollback`, {
        method: 'POST',
        body: JSON.stringify({
          expected_revision: selected.current_revision,
          target_revision: target,
        }),
      })
      await loadConfigurations(selected.id)
    }, 'Rollback created a new draft revision for validation and publication.')
  }

  const obj = parsedState.ok ? parsedState.obj : null
  const isModel = selected?.kind === 'model'
  const isOutreach = selected?.kind === 'outreach'
  const modelEnabled = Boolean(obj?.enabled)

  const toggleStringInArray = (field: string, itemKey: string) => {
    patchContent(draft => {
      const currentList = Array.isArray(draft[field]) ? (draft[field] as string[]) : []
      const exists = currentList.includes(itemKey)
      draft[field] = exists ? currentList.filter(k => k !== itemKey) : [...currentList, itemKey]
      return draft
    })
  }

  return (
    <div className="co-stack">
      <section className="co-card">
        <div className="co-card-head">
          <div>
            <span className="co-page-eyebrow">RESTRICTED AI &amp; OUTREACH GOVERNANCE</span>
            <h2>Support Policies &amp; AI Configuration</h2>
            <p className="co-page-subtitle">
              Configure AI model bounds, outreach escalation playbooks, secret references, offline validation tests, approvals, and rollbacks.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              className="co-btn-primary"
              type="button"
              disabled={loading || !institution || !program}
              onClick={() => void createProfile('model')}
            >
              + New AI Model Policy
            </button>
            <button
              className="co-btn-secondary"
              type="button"
              disabled={loading || !institution || !program}
              onClick={() => void createProfile('outreach')}
            >
              + New Outreach Policy
            </button>
          </div>
        </div>

        <div className="co-banner co-banner-info" style={{ marginBottom: 14 }}>
          <span>
            Profiles default to disabled until tested and published. AI profile tests validate bounds without calling external LLM APIs; outreach tests verify playbooks and test destinations without sending live external messages.
          </span>
        </div>

        {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
        {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

        <div className="co-action-strip" style={{ marginBottom: selected ? 16 : 0 }}>
          <label className="co-field-inline" style={{ flex: '1 1 360px' }}>
            <span>Active Policy Profile</span>
            <select
              value={selectedId}
              disabled={loading}
              onChange={event => {
                const id = event.target.value
                setSelectedId(id)
                if (id) {
                  void perform(() => loadHistory(id), 'Policy history loaded.')
                }
              }}
            >
              <option value="">Select a policy configuration…</option>
              {items.map(item => (
                <option key={item.id} value={item.id}>
                  {item.kind === 'model' ? 'AI Model Policy' : 'Outreach Channel Policy'} · {shortHandle(item.id, 'CFG')} · Rev #{item.current_revision}
                  {item.published_revision ? ` (Published #${item.published_revision})` : ' (Draft only)'}
                </option>
              ))}
            </select>
          </label>
          {selected && obj && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, paddingBottom: 4 }}>
              <span className={`co-pill ${modelEnabled ? 'co-pill-ok' : 'co-pill-warn'}`}>
                {modelEnabled ? 'Policy Enabled' : 'Disabled in Config'}
              </span>
              <span className="co-pill co-pill-neutral">{shortHandle(selected.id, 'CFG')}</span>
            </div>
          )}
        </div>

        {selected && (
          <div className="co-kpi-grid" style={{ marginBottom: 0 }}>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Current Draft Revision</span>
              <strong className="co-kpi-value">#{selected.current_revision}</strong>
              <span className="co-kpi-foot">Updated {formatDateTime(selected.updated_at)}</span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Published Active Revision</span>
              <strong className="co-kpi-value">
                {selected.published_revision ? `#${selected.published_revision}` : 'None'}
              </strong>
              <span className="co-kpi-foot">Runtime enforced revision</span>
            </div>
            <div className="co-kpi-card">
              <span className="co-kpi-label">Secret Credential Binding</span>
              <strong className="co-kpi-value" style={{ fontSize: 22, paddingTop: 6 }}>
                {hasStoredBinding ? 'Configured' : 'Unbound'}
              </strong>
              <span className="co-kpi-foot">Stored reference encrypted &amp; hidden</span>
            </div>
          </div>
        )}
      </section>

      {selected && (
        <>
          <section className="co-card">
            <div className="co-card-head">
              <div>
                <span className="co-page-eyebrow">POLICY PARAMETERS &amp; SAFETY BOUNDS</span>
                <h2>{isModel ? 'AI Model Provider & Runtime Limits' : 'Outreach Channel & Escalation Playbooks'}</h2>
              </div>
              <span className="co-pill co-pill-neutral">Draft Rev #{selected.current_revision}</span>
            </div>

            {!parsedState.ok && (
              <div className="co-banner co-banner-warn">
                <span>Advanced JSON currently has a syntax error ({parsedState.err}). Fix it below before structured fields sync.</span>
              </div>
            )}

            {obj && isModel && (
              <div className="co-stack" style={{ marginBottom: 16 }}>
                <div className="co-action-strip" style={{ marginBottom: 0 }}>
                  <label className="co-field-inline" style={{ minWidth: 250, flex: '1 1 250px' }}>
                    <span>AI Provider</span>
                    <select
                      value={String(obj.provider ?? 'unconfigured')}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, provider: e.target.value }))}
                    >
                      {PROVIDER_PRESETS.map(p => (
                        <option key={p.value} value={p.value}>{p.label}</option>
                      ))}
                      {!PROVIDER_PRESETS.some(p => p.value === String(obj.provider ?? '')) && obj.provider ? (
                        <option value={String(obj.provider)}>{String(obj.provider)}</option>
                      ) : null}
                    </select>
                  </label>

                  <label className="co-field-inline" style={{ flex: '1 1 210px' }}>
                    <span>Model / Deployment Name</span>
                    <input
                      value={String(obj.deployment ?? '')}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, deployment: e.target.value }))}
                      placeholder="gemini-2.5-flash"
                    />
                  </label>

                  <label className="co-field-inline" style={{ width: 120 }}>
                    <span>Timeout (sec)</span>
                    <input
                      type="number"
                      min={1}
                      max={60}
                      value={Number(obj.timeout_seconds ?? 10)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, timeout_seconds: Number(e.target.value) }))}
                    />
                  </label>

                  <label className="co-field-inline" style={{ width: 125 }}>
                    <span>Max Tool Calls</span>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={Number(obj.max_tool_calls ?? 3)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, max_tool_calls: Number(e.target.value) }))}
                    />
                  </label>

                  <label className="co-field-inline" style={{ width: 135 }}>
                    <span>Max Context Items</span>
                    <input
                      type="number"
                      min={1}
                      max={200}
                      value={Number(obj.max_context_items ?? 25)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, max_context_items: Number(e.target.value) }))}
                    />
                  </label>
                </div>

                <div className="co-sub-two">
                  <div className="co-attention-card">
                    <h4 style={{ marginTop: 0 }}>Permitted AI Capabilities</h4>
                    <div className="co-checklist">
                      {CAPABILITY_OPTIONS.map(cap => {
                        const list = Array.isArray(obj.allowed_capabilities) ? (obj.allowed_capabilities as string[]) : []
                        return (
                          <label key={cap.key} className="co-checklist-row" style={{ cursor: 'pointer' }}>
                            <span><strong>{cap.label}</strong></span>
                            <input
                              type="checkbox"
                              checked={list.includes(cap.key)}
                              disabled={loading}
                              onChange={() => toggleStringInArray('allowed_capabilities', cap.key)}
                            />
                          </label>
                        )
                      })}
                    </div>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12, fontSize: 13, fontWeight: 600 }}>
                      <input
                        type="checkbox"
                        checked={Boolean(obj.enabled)}
                        disabled={loading}
                        onChange={e => patchContent(d => ({ ...d, enabled: e.target.checked }))}
                      />
                      Enable AI execution for this profile when approved &amp; published
                    </label>
                  </div>

                  <div className="co-attention-card">
                    <h4 style={{ marginTop: 0 }}>Permitted Read-Tool Data Categories</h4>
                    <div className="co-checklist">
                      {DATA_CATEGORY_OPTIONS.map(cat => {
                        const list = Array.isArray(obj.data_categories) ? (obj.data_categories as string[]) : []
                        return (
                          <label key={cat.key} className="co-checklist-row" style={{ cursor: 'pointer' }}>
                            <span>{cat.label}</span>
                            <input
                              type="checkbox"
                              checked={list.includes(cat.key)}
                              disabled={loading}
                              onChange={() => toggleStringInArray('data_categories', cat.key)}
                            />
                          </label>
                        )
                      })}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {obj && isOutreach && (
              <div className="co-stack" style={{ marginBottom: 16 }}>
                <div className="co-action-strip" style={{ marginBottom: 0 }}>
                  <label className="co-field-inline" style={{ minWidth: 190 }}>
                    <span>Outreach Channel</span>
                    <input
                      value={String(obj.channel ?? 'synthetic_outreach')}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, channel: e.target.value }))}
                    />
                  </label>
                  <label className="co-field-inline" style={{ flex: '1 1 220px' }}>
                    <span>Approved Sender Identity</span>
                    <input
                      value={String(obj.approved_sender ?? '')}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, approved_sender: e.target.value }))}
                    />
                  </label>
                  <label className="co-field-inline" style={{ minWidth: 160 }}>
                    <span>Consent Policy</span>
                    <select
                      value={String(obj.consent_policy ?? 'required')}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, consent_policy: e.target.value }))}
                    >
                      <option value="required">Explicit Consent Required</option>
                      <option value="optional">Optional</option>
                    </select>
                  </label>
                  <label className="co-field-inline" style={{ width: 150 }}>
                    <span>Overdue Escalate (h)</span>
                    <input
                      type="number"
                      min={1}
                      value={Number(((obj.escalation_policy as Data | undefined)?.overdue_threshold_hours) ?? 24)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({
                        ...d,
                        escalation_policy: {
                          ...((d.escalation_policy as Data | undefined) ?? {}),
                          overdue_threshold_hours: Number(e.target.value),
                        },
                      }))}
                    />
                  </label>
                  <label className="co-field-inline" style={{ width: 155 }}>
                    <span>Max Active / Staff</span>
                    <input
                      type="number"
                      min={1}
                      value={Number(((obj.escalation_policy as Data | undefined)?.max_active_cases_per_counselor) ?? 10)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({
                        ...d,
                        escalation_policy: {
                          ...((d.escalation_policy as Data | undefined) ?? {}),
                          max_active_cases_per_counselor: Number(e.target.value),
                        },
                      }))}
                    />
                  </label>
                </div>

                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 16 }}>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 13, fontWeight: 600 }}>
                    <input
                      type="checkbox"
                      checked={Boolean(obj.enabled)}
                      disabled={loading}
                      onChange={e => patchContent(d => ({ ...d, enabled: e.target.checked }))}
                    />
                    Channel Enabled
                  </label>
                  <span style={{ fontSize: 12, color: 'var(--co-ink-muted)' }}>
                    Playbooks configured:{' '}
                    {Object.keys((obj.playbooks as Data | undefined) ?? {}).map(humanizeCode).join(', ') || 'None'}
                  </span>
                </div>
              </div>
            )}

            {/* Secret Reference Input */}
            <div className="co-action-strip">
              <label className="co-field-inline" style={{ flex: '1 1 360px' }}>
                <span>Institution-Bound Credential Reference (Never enter raw API keys)</span>
                <input
                  type="text"
                  value={credentialBinding}
                  onChange={event => setCredentialBinding(event.target.value)}
                  placeholder={
                    hasStoredBinding
                      ? 'Stored secret reference hidden (leave blank to keep existing)'
                      : 'secret-ref:institution-uuid:SECRET_NAME'
                  }
                  disabled={loading}
                />
              </label>
              {hasStoredBinding && (
                <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12, paddingBottom: 6 }}>
                  <input
                    type="checkbox"
                    checked={preserveBinding}
                    onChange={event => setPreserveBinding(event.target.checked)}
                    disabled={loading}
                  />
                  Preserve existing credential reference when blank
                </label>
              )}
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
              <button className="co-btn-secondary" type="button" disabled={loading} onClick={() => void saveDraft()}>
                Save Draft Revision
              </button>
              <button className="co-btn-secondary" type="button" disabled={loading} onClick={() => void testProfile()}>
                Test Profile
              </button>
              {isModel && (
                <button className="co-btn-secondary" type="button" disabled={loading} onClick={() => void approveProfile()}>
                  Approve Provider
                </button>
              )}
              <button className="co-btn-primary" type="button" disabled={loading} onClick={() => void publishProfile()}>
                Publish Tested Revision
              </button>
            </div>

            <details>
              <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 600, color: 'var(--co-brand-teal)' }}>
                Advanced JSON Configuration View (Synced Two-Way)
              </summary>
              <textarea
                className="p1-json-editor"
                rows={14}
                spellCheck={false}
                value={content}
                onChange={event => setContent(event.target.value)}
                disabled={loading}
                style={{ width: '100%', marginTop: 10 }}
              />
            </details>
          </section>

          {/* Provider Revocation & Revision Rollback */}
          <div className="co-sub-two">
            {isModel && (
              <section className="co-card">
                <div className="co-card-head">
                  <div>
                    <span className="co-page-eyebrow">EMERGENCY KILL SWITCH</span>
                    <h3>Disable / Revoke Active Provider</h3>
                  </div>
                  <span className="co-pill co-pill-danger">Immediate Effect</span>
                </div>
                <form
                  onSubmit={event => {
                    event.preventDefault()
                    void revokeProvider()
                  }}
                  style={{ display: 'grid', gap: 10 }}
                >
                  <label className="co-field-inline">
                    <span>Revocation Audit Reason</span>
                    <input
                      type="text"
                      value={revocationReason}
                      placeholder="Incident or policy rollback disablement"
                      onChange={event => setRevocationReason(event.target.value)}
                      disabled={loading}
                    />
                  </label>
                  <div>
                    <button className="p1-danger" type="submit" disabled={loading}>
                      Revoke Provider Approval
                    </button>
                  </div>
                </form>
              </section>
            )}

            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">SAFE CONFIGURATION RECOVERY</span>
                  <h3>Rollback to Earlier Revision</h3>
                </div>
                <span className="co-pill co-pill-neutral">Creates New Draft</span>
              </div>
              <form
                onSubmit={event => {
                  event.preventDefault()
                  void rollbackProfile()
                }}
                style={{ display: 'grid', gap: 10 }}
              >
                <label className="co-field-inline">
                  <span>Target Revision Number</span>
                  <input
                    type="number"
                    min="1"
                    value={targetRevision}
                    onChange={event => setTargetRevision(event.target.value)}
                  />
                </label>
                <div>
                  <button className="co-btn-secondary" type="submit" disabled={loading}>
                    Create Rollback Draft
                  </button>
                </div>
              </form>
            </section>
          </div>

          {/* Revision History & Redacted Audit History */}
          <div className="co-sub-two">
            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">VERSION LEDGER</span>
                  <h3>Revision History ({revisions.length})</h3>
                </div>
              </div>
              <div className="p1-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Rev</th>
                      <th>Status</th>
                      <th>Created</th>
                      <th>Test Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {revisions.map(item => (
                      <tr key={item.revision}>
                        <td><strong>#{item.revision}</strong></td>
                        <td>
                          <span className={`co-pill ${item.status === 'published' ? 'co-pill-ok' : 'co-pill-neutral'}`}>
                            {humanizeCode(item.status)}
                          </span>
                        </td>
                        <td>{formatDateTime(item.created_at)}</td>
                        <td>
                          {item.test_result ? (
                            <span className={`co-pill ${item.test_result.passed ? 'co-pill-ok' : 'co-pill-warn'}`}>
                              {item.test_result.passed === true ? 'Passed' : String(item.test_result.passed ?? 'Recorded')}
                            </span>
                          ) : (
                            'Not tested'
                          )}
                        </td>
                      </tr>
                    ))}
                    {!revisions.length && (
                      <tr><td colSpan={4}>No revisions returned.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="co-card">
              <div className="co-card-head">
                <div>
                  <span className="co-page-eyebrow">IMMUTABLE AUDIT TRAIL</span>
                  <h3>Redacted Audit History ({events.length})</h3>
                </div>
              </div>
              <div className="p1-table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Action</th>
                      <th>Rev</th>
                      <th>Actor</th>
                      <th>Decision Time</th>
                      <th>Correlation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {events.map((item, index) => (
                      <tr key={`${item.correlation_id}-${index}`}>
                        <td><strong>{humanizeCode(item.action)}</strong></td>
                        <td>#{item.revision}</td>
                        <td className="co-handle">{shortHandle(item.actor_id, 'USR')}</td>
                        <td>{formatDateTime(item.decision_at)}</td>
                        <td className="co-handle">{shortHandle(item.correlation_id, 'CORR')}</td>
                      </tr>
                    ))}
                    {!events.length && (
                      <tr><td colSpan={5}>No audit events returned.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}

      {!selected && (
        <section className="co-card">
          <div className="co-empty-box">
            No AI or outreach policy configuration selected. Create a new profile above or select an existing configuration (restricted to Configuration Administrators).
          </div>
        </section>
      )}
    </div>
  )
}
