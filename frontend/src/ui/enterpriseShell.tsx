import type { ReactNode } from 'react'
import {
  ENTERPRISE_TABS,
  type EnterpriseTab,
  PERSONA_CONFIG,
  type PersonaRole,
  type ScopeInstitution,
} from './enterpriseModel'

export function StatusPill({
  tone = 'neutral',
  children,
}: {
  tone?: 'ok' | 'warn' | 'danger' | 'info' | 'neutral'
  children: ReactNode
}) {
  return <span className={`co-pill co-pill-${tone}`}>{children}</span>
}

export function EnterpriseTopShell({
  authenticated,
  authInitializing,
  identityName,
  persona,
  onPersonaChange,
  institutions,
  institution,
  program,
  cohort,
  lastSyncedLabel,
  loading,
  onInstitutionChange,
  onProgramChange,
  onCohortChange,
  onRefresh,
  onSignOut,
  activeTab,
  onTabChange,
}: {
  authenticated: boolean
  authInitializing: boolean
  identityName: string
  persona: PersonaRole
  onPersonaChange: (next: PersonaRole) => void
  institutions: ScopeInstitution[]
  institution: string
  program: string
  cohort: string
  lastSyncedLabel: string
  loading: boolean
  onInstitutionChange: (id: string) => void
  onProgramChange: (id: string) => void
  onCohortChange: (id: string) => void
  onRefresh: () => void
  onSignOut: () => void
  activeTab: EnterpriseTab
  onTabChange: (tab: EnterpriseTab) => void
}) {
  const selectedInstitution = institutions.find(item => item.id === institution)
  const programs = selectedInstitution?.programs ?? []
  const selectedProgram = programs.find(item => item.id === program)
  const cohorts = selectedProgram?.cohorts ?? []
  const isDemoInstitution = (selectedInstitution?.name ?? '').toLowerCase().includes('demonstration')

  const personaTabs = PERSONA_CONFIG[persona].visibleTabs
  const businessTabs = ENTERPRISE_TABS.filter(t => t.id !== 'admin' && personaTabs.includes(t.id))
  const showAdminTab = persona === 'admin' || persona === 'manager' || persona === 'executive'

  return (
    <>
      <header className="co-topbar">
        <div className="co-topbar-inner">
          <div className="co-brand">
            <div className="co-brand-mark" aria-hidden="true">CO</div>
            <div className="co-brand-text">
              <strong>CohortOps</strong>
              <span>
                Academic Operations &amp; Learner Success Intelligence
                {selectedInstitution ? ` · ${selectedInstitution.name}` : ''}
              </span>
            </div>
          </div>

          <div className="co-header-meta">
            {isDemoInstitution && (
              <span className="co-sync-pill" title="Demonstration environment using synthetic sample data">
                Synthetic Demo Data
              </span>
            )}
            <span className="co-sync-pill">
              <span className={`co-dot ${authenticated ? '' : 'pending'}`} />
              {authInitializing
                ? 'Authenticating…'
                : authenticated
                  ? `Synced ${lastSyncedLabel || 'ready'}`
                  : 'Sign-in required'}
            </span>
            <label className="co-persona-switch">
              <span>Role Lens:</span>
              <select
                aria-label="Role view selector"
                value={persona}
                onChange={e => onPersonaChange(e.target.value as PersonaRole)}
              >
                {(Object.keys(PERSONA_CONFIG) as PersonaRole[]).map(key => (
                  <option key={key} value={key}>
                    {PERSONA_CONFIG[key].label}
                  </option>
                ))}
              </select>
            </label>
            <span className="co-sync-pill" title="Authenticated staff identity">{identityName}</span>
            <button type="button" className="co-btn-header" onClick={onSignOut}>
              Sign out
            </button>
          </div>
        </div>
      </header>

      <div className="co-subnav-shell">
        <div className="co-scope-bar">
          <div className="co-scope-controls">
            <label className="co-scope-field">
              Institution
              <select
                value={institution}
                disabled={!institutions.length || loading}
                onChange={e => onInstitutionChange(e.target.value)}
              >
                <option value="">Select institution</option>
                {institutions.map(item => (
                  <option key={item.id} value={item.id}>{item.name}</option>
                ))}
              </select>
            </label>

            <label className="co-scope-field">
              Programme
              <select
                value={program}
                disabled={!institution || loading}
                onChange={e => onProgramChange(e.target.value)}
              >
                <option value="">All permitted programmes</option>
                {programs.map(item => (
                  <option key={item.id} value={item.id}>{item.name}</option>
                ))}
              </select>
            </label>

            <label className="co-scope-field">
              Batch / Cohort
              <select
                value={cohort}
                disabled={!program || loading}
                onChange={e => onCohortChange(e.target.value)}
              >
                <option value="">All cohorts in programme</option>
                {cohorts.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.name} ({item.academic_year})
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="co-scope-actions">
            <button
              type="button"
              className="co-btn-secondary"
              onClick={onRefresh}
              disabled={loading || !authenticated || !institution}
            >
              {loading ? 'Refreshing…' : 'Refresh Workspace'}
            </button>
          </div>
        </div>

        <nav className="co-nav" aria-label="Primary workspaces">
          <div className="co-nav-group">
            {businessTabs.map(item => (
              <button
                key={item.id}
                type="button"
                className={`co-nav-tab ${activeTab === item.id ? 'active' : ''}`}
                onClick={() => onTabChange(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
          {showAdminTab && (
            <button
              type="button"
              className={`co-nav-tab co-nav-admin-tab ${activeTab === 'admin' ? 'active' : ''}`}
              onClick={() => onTabChange('admin')}
            >
              Admin &amp; Operations
            </button>
          )}
        </nav>
      </div>
    </>
  )
}
