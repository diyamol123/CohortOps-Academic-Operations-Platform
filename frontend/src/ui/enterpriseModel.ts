export type PersonaRole =
  | 'executive'
  | 'manager'
  | 'counselor'
  | 'coordinator'
  | 'admin'

export type EnterpriseTab =
  | 'operations'
  | 'findings'
  | 'cases'
  | 'capacity'
  | 'learners'
  | 'outcomes'
  | 'admin'

export type AdminSubTab =
  | 'sources'
  | 'access'
  | 'policies'
  | 'ai'
  | 'readiness'

export type ScopeCohort = { id: string; name: string; academic_year: string }
export type ScopeProgram = { id: string; name: string; cohorts: ScopeCohort[] }
export type ScopeInstitution = { id: string; name: string; programs: ScopeProgram[] }

export const PERSONA_CONFIG: Record<
  PersonaRole,
  { label: string; landingTab: EnterpriseTab; visibleTabs: EnterpriseTab[]; summary: string }
> = {
  executive: {
    label: 'Institutional Leadership',
    landingTab: 'operations',
    visibleTabs: ['operations', 'outcomes', 'findings', 'capacity', 'learners', 'cases'],
    summary: 'Institutional health, priority cohorts, team workload & observed outcomes',
  },
  manager: {
    label: 'Academic Manager',
    landingTab: 'operations',
    visibleTabs: ['operations', 'findings', 'capacity', 'cases', 'learners', 'outcomes'],
    summary: 'Batch alerts, caseload balancing, human approvals & support outcomes',
  },
  counselor: {
    label: 'Academic Counsellor',
    landingTab: 'cases',
    visibleTabs: ['cases', 'learners', 'findings', 'outcomes'],
    summary: 'Daily priority queue, learner evidence briefs, consent & follow-ups',
  },
  coordinator: {
    label: 'Trainer / Coordinator',
    landingTab: 'findings',
    visibleTabs: ['operations', 'findings', 'learners', 'outcomes'],
    summary: 'Batch engagement health, milestone trends & cohort support status',
  },
  admin: {
    label: 'Admin & Operations',
    landingTab: 'admin',
    visibleTabs: ['admin', 'operations', 'findings', 'cases', 'capacity', 'learners', 'outcomes'],
    summary: 'Data connectors, access governance, support policies, AI profiles & readiness',
  },
}

export const ENTERPRISE_TABS: Array<{ id: EnterpriseTab; label: string }> = [
  { id: 'operations', label: 'Overview' },
  { id: 'findings', label: 'Batch Alerts' },
  { id: 'cases', label: 'Learner Cases' },
  { id: 'capacity', label: 'Team Workload' },
  { id: 'learners', label: 'Learner Directory' },
  { id: 'outcomes', label: 'Outcomes & Impact' },
  { id: 'admin', label: 'Admin & Operations' },
]

export const ADMIN_SUBTABS: Array<{ id: AdminSubTab; label: string }> = [
  { id: 'sources', label: 'Data Sources & Health' },
  { id: 'policies', label: 'Support Policies & AI Governance' },
  { id: 'access', label: 'People & SSO Access' },
  { id: 'readiness', label: 'Retention & Rollout Readiness' },
]

export function detectDefaultPersona(tokenParsed: Record<string, unknown> | undefined): PersonaRole {
  const realmAccess = (tokenParsed?.realm_access ?? {}) as { roles?: unknown }
  const realmRoles = Array.isArray(realmAccess.roles) ? realmAccess.roles.map(String) : []
  const groups = Array.isArray(tokenParsed?.groups) ? tokenParsed.groups.map(String) : []
  const all = [...realmRoles, ...groups].map(s => s.toLowerCase())

  if (all.some(r => r.includes('counselor') || r.includes('counsellor'))) return 'counselor'
  if (all.some(r => r.includes('access_admin') || r.includes('configuration_admin') || r.includes('technical_operator'))) {
    return 'manager'
  }
  if (all.some(r => r.includes('auditor') || r.includes('leadership') || r.includes('owner'))) return 'executive'
  return 'manager'
}

export function getDisplayIdentity(tokenParsed: Record<string, unknown> | undefined): {
  name: string
  username: string
} {
  const name = typeof tokenParsed?.name === 'string' && tokenParsed.name.trim()
    ? tokenParsed.name.trim()
    : typeof tokenParsed?.preferred_username === 'string'
      ? tokenParsed.preferred_username
      : 'Authorized Staff'
  const username = typeof tokenParsed?.preferred_username === 'string'
    ? tokenParsed.preferred_username
    : 'staff'
  return { name, username }
}

export function formatShortDate(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

export function formatDateTime(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function shortHandle(uuid: unknown, prefix = 'ID'): string {
  if (typeof uuid !== 'string' || !uuid.trim()) return '—'
  return `${prefix}-${uuid.slice(0, 8).toUpperCase()}`
}

export function humanizeCode(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return '—'
  return value
    .replaceAll('_', ' ')
    .replace(/\b\w/g, c => c.toUpperCase())
}
