import { useCallback, useEffect, useState } from 'react'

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
    }, `Disabled ${kind} profile created.`)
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
    }, 'Draft saved as a new revision.')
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
    }, 'Configuration test completed. Review the recorded test result.')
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
    }, 'Provider approval recorded for the tested revision.')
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
    }, 'Publish request completed.')
  }

  async function rollbackProfile() {
    if (!selected) return

    const target = Number(targetRevision)
    if (!Number.isInteger(target) || target < 1) {
      setError('Enter a valid target revision.')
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
    }, 'Rollback created a new draft revision.')
  }

  return (
    <section className="p1-panel">
      <div className="p1-heading">
        <div>
          <span className="p1-kicker">RESTRICTED ADMINISTRATION</span>
          <h2>AI &amp; Outreach Integrations Configuration</h2>
        </div>
        <div className="p1-actions">
          <button
            className="p1-primary"
            type="button"
            disabled={loading || !institution || !program}
            onClick={() => void createProfile('model')}
          >
            Create model profile
          </button>
          <button
            className="p1-secondary"
            type="button"
            disabled={loading || !institution || !program}
            onClick={() => void createProfile('outreach')}
          >
            Create outreach channel
          </button>
        </div>
      </div>

      <p className="p1-muted">
        Profiles remain disabled by default. AI model tests validate without
        contacting an AI provider; outreach tests verify playbooks, escalation
        rules, credential reference format, and synthetic destinations without
        executing live external sends.
      </p>

      {error && <div className="p1-error" role="alert">{error}</div>}
      {notice && <div className="p1-notice" role="status">{notice}</div>}

      <div className="p1-form">
        <label>
          Configuration
          <select
            value={selectedId}
            disabled={loading}
            onChange={event => {
              const id = event.target.value
              setSelectedId(id)
              void perform(
                () => loadHistory(id),
                'Configuration history loaded.',
              )
            }}
          >
            <option value="">Select a configuration</option>
            {items.map(item => (
              <option key={item.id} value={item.id}>
                {item.kind} · {item.id} · revision {item.current_revision}
              </option>
            ))}
          </select>
        </label>
      </div>

      {selected && (
        <>
          <div className="p1-metrics">
            <div className="p1-metric">
              <span>Current revision</span>
              <strong>{selected.current_revision}</strong>
            </div>
            <div className="p1-metric">
              <span>Published revision</span>
              <strong>{selected.published_revision ?? 'None'}</strong>
            </div>
            <div className="p1-metric">
              <span>Credential binding</span>
              <strong>{hasStoredBinding ? 'Configured' : 'None'}</strong>
            </div>
          </div>

          <h3>Current draft content</h3>
          <label className="p1-form">
            Institution-bound credential reference
            <input
              type="text"
              value={credentialBinding}
              onChange={event => setCredentialBinding(event.target.value)}
              placeholder={
                hasStoredBinding
                  ? 'Stored secret reference hidden (enter replacement or keep existing)'
                  : 'secret-ref:institution-uuid:SECRET_NAME'
              }
              disabled={loading}
            />
            <small>
              Enter a secret reference only. Never enter the actual API key here.
            </small>
          </label>
          {hasStoredBinding && (
            <label className="p1-check">
              <input
                type="checkbox"
                checked={preserveBinding}
                onChange={event => setPreserveBinding(event.target.checked)}
                disabled={loading}
              />
              Keep existing stored credential binding when input is blank
            </label>
          )}
          <label className="p1-form">
            JSON configuration
            <textarea
              className="p1-json-editor"
              rows={18}
              spellCheck={false}
              value={content}
              onChange={event => setContent(event.target.value)}
              disabled={loading}
            />
          </label>

          <div className="p1-actions">
            <button className="p1-secondary" type="button"
              disabled={loading} onClick={() => void saveDraft()}>
              Save draft
            </button>
            <button className="p1-secondary" type="button"
              disabled={loading} onClick={() => void testProfile()}>
              Test profile
            </button>
            {selected.kind === 'model' && (
              <button className="p1-secondary" type="button"
                disabled={loading} onClick={() => void approveProfile()}>
                Approve provider
              </button>
            )}
            <button className="p1-primary" type="button"
              disabled={loading} onClick={() => void publishProfile()}>
              Publish tested revision
            </button>
          </div>

          {selected.kind === 'model' && (
            <>
              <h3>Disable / revoke active provider</h3>
              <form className="p1-inline" onSubmit={event => {
                event.preventDefault()
                void revokeProvider()
              }}>
                <label>
                  Revocation reason
                  <input
                    type="text"
                    value={revocationReason}
                    placeholder="Incident or policy rollback disablement"
                    onChange={event => setRevocationReason(event.target.value)}
                    disabled={loading}
                  />
                </label>
                <button className="p1-danger" disabled={loading}>
                  Revoke provider
                </button>
              </form>
            </>
          )}

          <h3>Revision history</h3>
          <div className="p1-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Revision</th>
                  <th>Status</th>
                  <th>Created</th>
                  <th>Test result</th>
                </tr>
              </thead>
              <tbody>
                {revisions.map(item => (
                  <tr key={item.revision}>
                    <td>{item.revision}</td>
                    <td>{item.status}</td>
                    <td>{item.created_at}</td>
                    <td>{item.test_result
                      ? String(item.test_result.passed ?? 'Recorded')
                      : 'Not tested'}</td>
                  </tr>
                ))}
                {!revisions.length && (
                  <tr><td colSpan={4}>No revisions returned.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <h3>Rollback to an earlier revision</h3>
          <form className="p1-inline" onSubmit={event => {
            event.preventDefault()
            void rollbackProfile()
          }}>
            <label>
              Target revision
              <input
                type="number"
                min="1"
                value={targetRevision}
                onChange={event => setTargetRevision(event.target.value)}
              />
            </label>
            <button className="p1-secondary" disabled={loading}>
              Create rollback draft
            </button>
          </form>

          <h3>Redacted audit history</h3>
          <div className="p1-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Revision</th>
                  <th>Actor</th>
                  <th>Decision time</th>
                  <th>Correlation ID</th>
                </tr>
              </thead>
              <tbody>
                {events.map((item, index) => (
                  <tr key={`${item.correlation_id}-${index}`}>
                    <td>{item.action}</td>
                    <td>{item.revision}</td>
                    <td>{item.actor_id}</td>
                    <td>{item.decision_at}</td>
                    <td>{item.correlation_id}</td>
                  </tr>
                ))}
                {!events.length && (
                  <tr><td colSpan={5}>No audit events returned.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {!selected && (
        <p className="p1-muted">
          No model configuration selected. Create a profile or select an
          existing configuration. Access is restricted by backend role checks.
        </p>
      )}
    </section>
  )
}
