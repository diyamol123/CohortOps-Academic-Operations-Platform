import { useCallback, useEffect, useState } from 'react'
import { getFreshAccessToken, initializeKeycloak, keycloak, logoutKeycloak } from './keycloak'
import './P1Workspace.css'
import './enterprise.css'
import {
  ADMIN_SUBTABS,
  type AdminSubTab,
  detectDefaultPersona,
  type EnterpriseTab,
  formatDateTime,
  getDisplayIdentity,
  humanizeCode,
  PERSONA_CONFIG,
  type PersonaRole,
  type ScopeInstitution,
  shortHandle,
} from './ui/enterpriseModel'
import { EnterpriseTopShell } from './ui/enterpriseShell'
import BatchAlertsWorkspace from './ui/BatchAlertsWorkspace'
import CounsellorCaseWorkspace from './ui/CounsellorCaseWorkspace'
import ExecutiveOverview from './ui/ExecutiveOverview'
import LearnerDirectoryAndProfile from './ui/LearnerDirectoryAndProfile'
import P2Monitoring from './P2Monitoring'
import P3AdminConfiguration from './P3AdminConfiguration'
import P4TeamCapacity from './P4TeamCapacity'
import P5GovernanceAndReadiness from './P5GovernanceAndReadiness'
import P5OutcomeIntelligence from './P5OutcomeIntelligence'

type Tab = EnterpriseTab
type Data = Record<string, unknown>

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

function asArray(value: unknown): Data[] {
  return Array.isArray(value) ? (value as Data[]) : []
}

export default function P1Workspace() {
  const [authenticated, setAuthenticated] = useState(Boolean(keycloak.authenticated))
  const [authInitializing, setAuthInitializing] = useState(true)

  const [institution, setInstitution] = useState('')
  const [program, setProgram] = useState('')
  const [cohort, setCohort] = useState('')
  const [availableInstitutions, setAvailableInstitutions] = useState<ScopeInstitution[]>([])
  const [persona, setPersona] = useState<PersonaRole>('manager')
  const [tab, setTab] = useState<Tab>('operations')
  const [adminSubTab, setAdminSubTab] = useState<AdminSubTab>('sources')
  const [lastSyncedLabel, setLastSyncedLabel] = useState('')
  const [data, setData] = useState<unknown>(null)
  const [opsFindings, setOpsFindings] = useState<Data[]>([])
  const [opsCapacity, setOpsCapacity] = useState<Data | null>(null)
  const [opsOutcomes, setOpsOutcomes] = useState<Data | null>(null)
  const [opsFeedHealth, setOpsFeedHealth] = useState<Data | null>(null)
  const [findingMembersDetail, setFindingMembersDetail] = useState<Data | null>(null)
  const [directoryLearners, setDirectoryLearners] = useState<Data[]>([])
  const [directoryCases, setDirectoryCases] = useState<Data[]>([])
  const [selectedLearnerId, setSelectedLearnerId] = useState('')
  const [learnerProfileDetail, setLearnerProfileDetail] = useState<Data | null>(null)
  const [learnerProfileConsents, setLearnerProfileConsents] = useState<Data[]>([])
  const [selectedCaseDetail, setSelectedCaseDetail] = useState<Data | null>(null)
  const [selectedRunDetail, setSelectedRunDetail] = useState<Data | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [findingId, setFindingId] = useState('')
  const [findingRevision, setFindingRevision] = useState('1')
  const [casePlanDraft, setCasePlanDraft] = useState<Data | null>(null)
  const [capacityFindingId, setCapacityFindingId] = useState('')
  const [capacityFindingRev, setCapacityFindingRev] = useState('1')

  const request = useCallback(async (path: string, options: RequestInit = {}) => {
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
  }, [])

  const fetchMergedCapacity = useCallback(
    async (instId: string, progId: string, cohId: string, instList: ScopeInstitution[]) => {
      const targetProgs = progId.trim()
        ? [progId.trim()]
        : (instList.find(i => i.id === instId)?.programs.map(p => p.id) ?? [])
      if (!targetProgs.length) return null
      const results = await Promise.allSettled(
        targetProgs.map(pid => {
          const qp = new URLSearchParams({ institution_id: instId, program_id: pid })
          if (cohId.trim()) qp.set('cohort_id', cohId.trim())
          return request(`/team-capacity?${qp}`)
        }),
      )
      const mergedTeams: Data[] = []
      const seenTeamIds = new Set<string>()
      let openTotal = 0
      let overdueTotal = 0
      results.forEach(res => {
        if (res.status === 'fulfilled' && res.value) {
          openTotal += Number(res.value.open_cases_total ?? 0)
          overdueTotal += Number(res.value.overdue_follow_ups_total ?? 0)
          asArray(res.value.teams).forEach(t => {
            const tid = String(t.team_id ?? '')
            if (tid && !seenTeamIds.has(tid)) {
              seenTeamIds.add(tid)
              mergedTeams.push(t)
            }
          })
        }
      })
      if (results.length === 1 && results[0].status === 'fulfilled' && results[0].value) {
        return results[0].value
      }
      return mergedTeams.length
        ? { teams: mergedTeams, open_cases_total: openTotal, overdue_follow_ups_total: overdueTotal }
        : null
    },
    [request],
  )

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

            const defaultPersona = detectDefaultPersona(keycloak.tokenParsed as Record<string, unknown> | undefined)
            setPersona(defaultPersona)
            const initialTab = PERSONA_CONFIG[defaultPersona].landingTab
            setTab(initialTab)

            const onlyInstitution = available.length === 1 ? available[0] : undefined
            const onlyProgram = onlyInstitution?.programs.length === 1
              ? onlyInstitution.programs[0]
              : undefined
            const onlyCohort = onlyProgram?.cohorts.length === 1
              ? onlyProgram.cohorts[0]
              : undefined

            const initInst = onlyInstitution?.id ?? available[0]?.id ?? ''
            const initProg = onlyProgram?.id ?? ''
            const initCohort = onlyCohort?.id ?? ''
            setInstitution(initInst)
            setProgram(initProg)
            setCohort(initCohort)

            if (!available.length) {
              setError('Your account has no active institution access grant.')
            } else if (initInst) {
              const p = new URLSearchParams({ institution_id: initInst })
              if (initProg) p.set('program_id', initProg)
              if (initCohort) p.set('cohort_id', initCohort)
              try {
                if (initialTab === 'operations') {
                  const [summaryRes, findingsRes, capRes, outRes, healthRes] = await Promise.allSettled([
                    request(`/operations/summary?${p}`),
                    request(`/operations/findings?${p}`),
                    initProg ? request(`/team-capacity?${p}`) : Promise.resolve(null),
                    request(`/outcomes?${p}`),
                    initProg && initCohort ? request(`/connector-monitoring/health?${p}`) : Promise.resolve(null),
                  ])
                  if (active) {
                    if (summaryRes.status === 'fulfilled') setData(summaryRes.value)
                    if (findingsRes.status === 'fulfilled') setOpsFindings(asArray(findingsRes.value?.items))
                    setOpsCapacity(capRes.status === 'fulfilled' ? capRes.value : null)
                    setOpsOutcomes(outRes.status === 'fulfilled' ? outRes.value : null)
                    setOpsFeedHealth(healthRes.status === 'fulfilled' ? healthRes.value : null)
                  }
                } else if (initialTab === 'findings') {
                  const [fOps, fList] = await Promise.all([
                    request(`/operations/findings?${p}`),
                    request(`/findings?${p}`),
                  ])
                  const items = asArray(fOps?.items)
                  if (active) {
                    setOpsFindings(items)
                    setData(fList)
                    const first = items[0]
                    const firstId = typeof first?.finding_id === 'string' ? first.finding_id : ''
                    const firstRev = typeof first?.revision === 'number' ? String(first.revision) : '1'
                    if (firstId) {
                      setFindingId(firstId)
                      setFindingRevision(firstRev)
                      const mRes = await request(
                        `/findings/${encodeURIComponent(firstId)}/members?institution_id=${encodeURIComponent(initInst)}&revision=${firstRev}`,
                      )
                      if (active) setFindingMembersDetail(mRes)
                    }
                  }
                } else if (initialTab === 'learners') {
                  const [lRes, cRes] = await Promise.allSettled([
                    request(`/learners?${p}`),
                    request(`/cases?${p}`),
                  ])
                  if (active) {
                    if (lRes.status === 'fulfilled') setDirectoryLearners(asArray(lRes.value?.items))
                    if (cRes.status === 'fulfilled') setDirectoryCases(asArray(cRes.value?.items))
                  }
                } else if (initialTab === 'cases') {
                  const [cRes, lRes, capVal] = await Promise.allSettled([
                    request(`/cases?${p}`),
                    request(`/learners?${p}`),
                    fetchMergedCapacity(initInst, initProg, initCohort, available),
                  ])
                  if (active) {
                    const cItems = cRes.status === 'fulfilled' ? asArray(cRes.value?.items) : []
                    setDirectoryCases(cItems)
                    if (lRes.status === 'fulfilled') setDirectoryLearners(asArray(lRes.value?.items))
                    if (capVal.status === 'fulfilled' && capVal.value) setOpsCapacity(capVal.value)
                    const firstOpen = cItems.find(c => String(c.status ?? '') !== 'resolved') ?? cItems[0]
                    if (firstOpen?.id) {
                      const d = await request(
                        `/cases/${encodeURIComponent(String(firstOpen.id))}?institution_id=${encodeURIComponent(initInst)}`,
                      )
                      if (active) setSelectedCaseDetail(d)
                    }
                  }
                }
                if (active) {
                  setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
                }
              } catch {
                // Non-fatal initial load notice handled cleanly inside active workspace
              }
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
  }, [request, fetchMergedCapacity])

  function filters(includeProgram = true) {
    const params = new URLSearchParams({ institution_id: institution.trim() })
    if (includeProgram && program.trim()) params.set('program_id', program.trim())
    if (cohort.trim()) params.set('cohort_id', cohort.trim())
    return `?${params}`
  }

  async function refresh(selectedTab: Tab = tab, nextAdminSubTab: AdminSubTab = adminSubTab) {
    if (!authenticated || !institution.trim()) {
      setError('Sign in and select an authorized institution.')
      return
    }
    setLoading(true)
    setError('')
    setNotice('')
    setSelectedRunDetail(null)
    try {
      if (selectedTab === 'capacity' || selectedTab === 'outcomes') {
        setData(null)
        return
      }
      if (selectedTab === 'admin') {
        if (nextAdminSubTab === 'ai') {
          setData(await request(`/agent-runs${filters()}`))
          setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
        } else {
          setData(null)
        }
        return
      }
      if (selectedTab === 'cases') {
        const [cRes, lRes, capVal] = await Promise.allSettled([
          request(`/cases${filters()}`),
          request(`/learners${filters()}`),
          fetchMergedCapacity(institution.trim(), program, cohort, availableInstitutions),
        ])
        if (cRes.status === 'rejected') throw cRes.reason
        const cItems = asArray(cRes.value?.items)
        setDirectoryCases(cItems)
        setData(cRes.value)
        if (lRes.status === 'fulfilled') setDirectoryLearners(asArray(lRes.value?.items))
        if (capVal.status === 'fulfilled' && capVal.value) setOpsCapacity(capVal.value)
        const currentCaseId = String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
        const target =
          cItems.find(c => String(c.id ?? '') === currentCaseId) ??
          cItems.find(c => String(c.status ?? '') !== 'resolved') ??
          cItems[0]
        if (target?.id) {
          const d = await request(
            `/cases/${encodeURIComponent(String(target.id))}?institution_id=${encodeURIComponent(institution.trim())}`,
          )
          setSelectedCaseDetail(d)
        } else {
          setSelectedCaseDetail(null)
        }
        setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
        return
      }
      if (selectedTab === 'operations') {
        const [summaryRes, findingsRes, capRes, outRes, healthRes] = await Promise.allSettled([
          request(`/operations/summary${filters()}`),
          request(`/operations/findings${filters()}`),
          program.trim() ? request(`/team-capacity${filters()}`) : Promise.resolve(null),
          request(`/outcomes${filters()}`),
          program.trim() && cohort.trim() ? request(`/connector-monitoring/health${filters()}`) : Promise.resolve(null),
        ])
        if (summaryRes.status === 'rejected') throw summaryRes.reason
        setData(summaryRes.value)
        setOpsFindings(findingsRes.status === 'fulfilled' ? asArray(findingsRes.value?.items) : [])
        setOpsCapacity(capRes.status === 'fulfilled' ? capRes.value : null)
        setOpsOutcomes(outRes.status === 'fulfilled' ? outRes.value : null)
        setOpsFeedHealth(healthRes.status === 'fulfilled' ? healthRes.value : null)
        setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
        return
      }
      if (selectedTab === 'findings') {
        const [fOps, fList] = await Promise.all([
          request(`/operations/findings${filters()}`),
          request(`/findings${filters()}`),
        ])
        const nextOps = asArray(fOps?.items)
        setOpsFindings(nextOps)
        setData(fList)
        const target =
          nextOps.find(f => String(f.finding_id ?? '') === findingId) ??
          nextOps[0]
        const targetId = typeof target?.finding_id === 'string' ? target.finding_id : ''
        const targetRev = typeof target?.revision === 'number' ? String(target.revision) : '1'
        if (targetId) {
          setFindingId(targetId)
          setFindingRevision(targetRev)
          const memRes = await request(
            `/findings/${encodeURIComponent(targetId)}/members?institution_id=${encodeURIComponent(institution.trim())}&revision=${targetRev}`,
          )
          setFindingMembersDetail(memRes)
        } else {
          setFindingMembersDetail(null)
        }
        setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
        return
      }
      if (selectedTab === 'learners') {
        const [lRes, cRes] = await Promise.allSettled([
          request(`/learners${filters()}`),
          request(`/cases${filters()}`),
        ])
        if (lRes.status === 'rejected') throw lRes.reason
        setDirectoryLearners(asArray(lRes.value?.items))
        setDirectoryCases(cRes.status === 'fulfilled' ? asArray(cRes.value?.items) : [])
        setData(lRes.value)
        setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
        return
      }
      const res = await request(`/operations/summary${filters()}`)
      setData(res)
      setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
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

  async function reloadCasesQueue(targetCaseId?: string) {
    const cRes = await request(`/cases${filters()}`)
    const cItems = asArray(cRes?.items)
    setDirectoryCases(cItems)
    const idToInspect =
      targetCaseId ??
      String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
    const resolvedTarget =
      cItems.find(c => String(c.id ?? '') === idToInspect) ??
      cItems.find(c => String(c.status ?? '') !== 'resolved') ??
      cItems[0]
    if (resolvedTarget?.id) {
      const detail = await request(
        `/cases/${encodeURIComponent(String(resolvedTarget.id))}?institution_id=${encodeURIComponent(institution.trim())}`,
      )
      setSelectedCaseDetail(detail)
    }
    setLastSyncedLabel(new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }))
  }

  async function handleCreateCase(enrollmentId: string, concernText: string) {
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
          enrollment_id: enrollmentId.trim(),
          concern: concernText.trim(),
        }),
      })
      await reloadCasesQueue(typeof result?.id === 'string' ? result.id : undefined)
      setNotice('Support case opened and loaded in workspace.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to open support case.')
    } finally {
      setLoading(false)
    }
  }

  async function handleCaseAction(payload: {
    caseId: string
    programId: string
    expectedRevision: number
    action: string
    team_id?: string
    assignee_id?: string
    reason?: string
    disposition?: string
    follow_up_title?: string
    follow_up_due_at?: string
  }) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/cases/${encodeURIComponent(payload.caseId.trim())}/actions`, {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: payload.programId || program.trim(),
          expected_revision: payload.expectedRevision,
          action: payload.action,
          ...(payload.team_id ? { team_id: payload.team_id } : {}),
          ...(payload.assignee_id ? { assignee_id: payload.assignee_id } : {}),
          ...(payload.reason ? { reason: payload.reason } : {}),
          ...(payload.disposition ? { disposition: payload.disposition } : {}),
          ...(payload.follow_up_title ? { follow_up_title: payload.follow_up_title } : {}),
          ...(payload.follow_up_due_at ? { follow_up_due_at: payload.follow_up_due_at } : {}),
        }),
      })
      await reloadCasesQueue(payload.caseId)
      setNotice(
        payload.action === 'follow_up'
          ? 'Follow-up task added to case checklist.'
          : `Case status updated (${payload.action}).`,
      )
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Case update failed.')
    } finally {
      setLoading(false)
    }
  }

  async function handlePatchFollowUp(payload: {
    followUpId: string
    programId: string
    expectedRevision: number
    status: string
  }) {
    const activeCaseId = String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/follow-ups/${encodeURIComponent(payload.followUpId)}`, {
        method: 'PATCH',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: payload.programId || program.trim(),
          expected_revision: payload.expectedRevision,
          status: payload.status,
        }),
      })
      await reloadCasesQueue(activeCaseId)
      setNotice(`Follow-up marked ${payload.status.replaceAll('_', ' ')}.`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to update follow-up status.')
    } finally {
      setLoading(false)
    }
  }

  async function loadMembersById(targetFindingId: string, targetRevision: string) {
    setLoading(true)
    setError('')
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
        revision: targetRevision,
      })
      const detail = await request(`/findings/${encodeURIComponent(targetFindingId.trim())}/members?${params}`)
      setFindingMembersDetail(detail)
      setFindingId(targetFindingId)
      setFindingRevision(targetRevision)
      setNotice('Finding membership loaded using current access permissions.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load members.')
    } finally {
      setLoading(false)
    }
  }

  async function openLearner360(targetLearnerId: string) {
    if (!institution.trim() || !targetLearnerId.trim()) return
    window.scrollTo({ top: 0, behavior: 'auto' })
    setLoading(true)
    setError('')
    setNotice('')
    setSelectedLearnerId(targetLearnerId)
    setLearnerProfileDetail(null)
    setLearnerProfileConsents([])
    try {
      const params = new URLSearchParams({ institution_id: institution.trim() })
      const [profileRes, casesRes] = await Promise.all([
        request(`/learners/${encodeURIComponent(targetLearnerId)}?${params}`),
        request(`/cases${filters()}`),
      ])
      setLearnerProfileDetail(profileRes)
      setDirectoryCases(asArray(casesRes?.items))
      const enrollments = asArray(profileRes?.enrollments)
      const firstEnr = enrollments[0]
      if (firstEnr?.id && firstEnr?.program_id) {
        const cParams = new URLSearchParams({
          institution_id: institution.trim(),
          program_id: String(firstEnr.program_id),
        })
        try {
          const consentRes = await request(
            `/learners/${encodeURIComponent(String(firstEnr.id))}/consent?${cParams}`,
          )
          setLearnerProfileConsents(asArray(consentRes?.items))
        } catch {
          setLearnerProfileConsents([])
        }
      }
      setNotice('Learner 360 profile loaded.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load learner profile.')
    } finally {
      setLoading(false)
    }
  }

  async function inspectCase(targetCaseId: string) {
    window.scrollTo({ top: 0, behavior: 'auto' })
    setLoading(true)
    setError('')
    setNotice('')
    setCasePlanDraft(null)
    try {
      const params = new URLSearchParams({ institution_id: institution.trim() })
      const [detailRes, casesRes, learnersRes, capRes] = await Promise.allSettled([
        request(`/cases/${encodeURIComponent(targetCaseId)}?${params}`),
        directoryCases.length ? Promise.resolve(null) : request(`/cases${filters()}`),
        directoryLearners.length ? Promise.resolve(null) : request(`/learners${filters()}`),
        opsCapacity ? Promise.resolve(null) : fetchMergedCapacity(institution.trim(), program, cohort, availableInstitutions),
      ])
      if (detailRes.status === 'rejected') throw detailRes.reason
      setSelectedCaseDetail(detailRes.value)
      if (casesRes.status === 'fulfilled' && casesRes.value) {
        setDirectoryCases(asArray(casesRes.value?.items))
      }
      if (learnersRes.status === 'fulfilled' && learnersRes.value) {
        setDirectoryLearners(asArray(learnersRes.value?.items))
      }
      if (capRes.status === 'fulfilled' && capRes.value) {
        setOpsCapacity(capRes.value)
      }
      setNotice('Case detail and evidence-linked brief loaded.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load case details.')
    } finally {
      setLoading(false)
    }
  }

  async function handleSaveConsent(payload: {
    enrollmentId: string
    programId: string
    channel: string
    consentStatus: string
    destination: string
  }) {
    const activeCaseId = String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/learners/${encodeURIComponent(payload.enrollmentId)}/consent`, {
        method: 'PUT',
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: payload.programId || program.trim(),
          channel: payload.channel,
          consent_status: payload.consentStatus,
          ...(payload.destination.trim() ? { recipient_destination: payload.destination.trim() } : {}),
          evidence: { source: 'case_detail_ui' },
        }),
      })
      await reloadCasesQueue(activeCaseId)
      setNotice('Learner outreach consent updated.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to update consent.')
    } finally {
      setLoading(false)
    }
  }

  async function handleDraftPlan(payload: {
    caseId: string
    programId: string
    playbookKey: string
    destination: string
  }) {
    if (!payload.caseId || !payload.playbookKey.trim()) return
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const created = await request('/proposals/intervention-plans', {
        method: 'POST',
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: payload.programId || program.trim(),
          case_id: payload.caseId,
          playbook_key: payload.playbookKey.trim(),
          ...(payload.destination.trim() ? { recipient_destination: payload.destination.trim() } : {}),
        }),
      })
      setCasePlanDraft(created)
      setNotice('Intervention plan draft ready. Review eligibility and approve below.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to draft intervention plan.')
    } finally {
      setLoading(false)
    }
  }

  async function handleApprovePlan() {
    if (!casePlanDraft) return
    const content = (casePlanDraft.content ?? {}) as Data
    const enrId = typeof content.enrollment_id === 'string' ? content.enrollment_id : ''
    const progId = typeof casePlanDraft.program_id === 'string' ? casePlanDraft.program_id : program.trim()
    const activeCaseId = String(content.case_id ?? ((selectedCaseDetail?.case as Data | undefined)?.id ?? ''))
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/proposals/${encodeURIComponent(String(casePlanDraft.id))}/approve`, {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: JSON.stringify({
          institution_id: institution.trim(),
          program_id: progId,
          expected_revision: Number(casePlanDraft.revision ?? 1),
          selected_target_ids: [enrId],
        }),
      })
      setCasePlanDraft(null)
      await reloadCasesQueue(activeCaseId)
      setNotice('Intervention plan approved and bound. Dispatch outreach when ready.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Intervention plan approval failed.')
    } finally {
      setLoading(false)
    }
  }

  async function handleDispatchCommand(cmdId: string) {
    const activeCaseId = String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
    setLoading(true)
    setError('')
    setNotice('')
    try {
      await request(`/commands/${encodeURIComponent(cmdId)}/dispatch`, {
        method: 'POST',
        body: JSON.stringify({ institution_id: institution.trim(), limit: 10 }),
      })
      await reloadCasesQueue(activeCaseId)
      setNotice('Outreach dispatched. Case timeline and delivery status updated.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Outreach dispatch failed.')
    } finally {
      setLoading(false)
    }
  }

  async function inspectAgentRun(runId: string) {
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const params = new URLSearchParams({ institution_id: institution.trim() })
      const detail = await request(`/agent-runs/${encodeURIComponent(runId)}?${params}`)
      setSelectedRunDetail(detail)
      setNotice('AgentRun details loaded.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load AgentRun details.')
    } finally {
      setLoading(false)
    }
  }

  async function handlePrepareBrief(runId: string, targetProgramId: string) {
    const activeCaseId = String(((selectedCaseDetail?.case as Data | undefined)?.id) ?? '')
    setLoading(true)
    setError('')
    setNotice('')
    try {
      const params = new URLSearchParams({
        institution_id: institution.trim(),
        program_id: targetProgramId.trim(),
      })
      await request(
        `/agent-runs/${encodeURIComponent(runId.trim())}/case-brief?${params}`,
        { method: 'POST' },
      )
      await reloadCasesQueue(activeCaseId)
      setNotice('Evidence-linked CaseBrief generated for this case.')
    } catch (e) {
      setError(e instanceof Error ? e.message : 'CaseBrief preparation failed.')
    } finally {
      setLoading(false)
    }
  }

  const record = data && typeof data === 'object' && !Array.isArray(data) ? data as Data : null
  const items = record && Array.isArray(record.items) ? record.items : null
  const tokenParsed = keycloak.tokenParsed as Record<string, unknown> | undefined
  const identity = getDisplayIdentity(tokenParsed)
  const currentUserId = typeof tokenParsed?.sub === 'string' ? tokenParsed.sub : identity.username
  const selectedInstObj = availableInstitutions.find(item => item.id === institution)
  const selectedProgObj = selectedInstObj?.programs.find(item => item.id === program)
  const selectedCohortObj = selectedProgObj?.cohorts.find(item => item.id === cohort)

  return (
    <div className="co-app">
      <EnterpriseTopShell
        authenticated={authenticated}
        authInitializing={authInitializing}
        identityName={identity.name}
        persona={persona}
        onPersonaChange={nextPersona => {
          setPersona(nextPersona)
          const landing = PERSONA_CONFIG[nextPersona].landingTab
          setTab(landing)
          void refresh(landing)
        }}
        institutions={availableInstitutions}
        institution={institution}
        program={program}
        cohort={cohort}
        lastSyncedLabel={lastSyncedLabel}
        loading={loading}
        onInstitutionChange={id => {
          const selected = availableInstitutions.find(item => item.id === id)
          const programs = selected?.programs ?? []
          const nextProgram = programs.length === 1 ? programs[0] : undefined
          const cohorts = nextProgram?.cohorts ?? []
          setInstitution(id)
          setProgram(nextProgram?.id ?? '')
          setCohort(cohorts.length === 1 ? cohorts[0].id : '')
          setData(null)
          setOpsFindings([])
          setSelectedCaseDetail(null)
          setSelectedLearnerId('')
          setLearnerProfileDetail(null)
          setLearnerProfileConsents([])
        }}
        onProgramChange={id => {
          const selected = availableInstitutions
            .find(item => item.id === institution)
            ?.programs.find(item => item.id === id)
          const cohorts = selected?.cohorts ?? []
          setProgram(id)
          setCohort(cohorts.length === 1 ? cohorts[0].id : '')
          setData(null)
          setOpsFindings([])
          setSelectedCaseDetail(null)
          setSelectedLearnerId('')
          setLearnerProfileDetail(null)
          setLearnerProfileConsents([])
        }}
        onCohortChange={id => {
          setCohort(id)
          setData(null)
          setOpsFindings([])
        }}
        onRefresh={() => void refresh(tab)}
        onSignOut={() => void logoutKeycloak()}
        activeTab={tab}
        onTabChange={nextTab => {
          window.scrollTo({ top: 0, behavior: 'auto' })
          setTab(nextTab)
          void refresh(nextTab)
        }}
      />

      <main className="co-main">
        {error && <div className="co-banner co-banner-error" role="alert"><span>{error}</span></div>}
        {notice && <div className="co-banner co-banner-notice" role="status"><span>{notice}</span></div>}

        {tab === 'capacity' ? (
          <P4TeamCapacity
            institution={institution}
            program={program}
            cohort={cohort}
            request={request}
            initialFindingId={capacityFindingId}
            initialFindingRevision={capacityFindingRev}
            onInspectCase={(targetId) => {
              setTab('cases')
              void inspectCase(targetId)
            }}
          />
        ) : tab === 'outcomes' ? (
          <P5OutcomeIntelligence
            institution={institution}
            program={program}
            cohort={cohort}
            request={request}
            getToken={getFreshAccessToken}
          />
        ) : tab === 'admin' ? (
          <div>
            <div className="co-page-header">
              <div>
                <span className="co-page-eyebrow">RESTRICTED OPERATIONS CONSOLE</span>
                <h1 className="co-page-title">Admin &amp; Operations</h1>
                <p className="co-page-subtitle">
                  Data source connections, support policies, AI governance &amp; execution traces, SSO access, and rollout readiness.
                </p>
              </div>
            </div>
            <div className="co-subtabs" role="tablist" aria-label="Administration areas">
              {[
                ...ADMIN_SUBTABS,
                { id: 'ai' as AdminSubTab, label: 'AI Governance & Traces' },
              ].map(st => (
                <button
                  key={st.id}
                  type="button"
                  role="tab"
                  aria-selected={adminSubTab === st.id}
                  className={`co-subtab ${adminSubTab === st.id ? 'active' : ''}`}
                  onClick={() => {
                    setAdminSubTab(st.id)
                    void refresh('admin', st.id)
                  }}
                >
                  {st.label}
                </button>
              ))}
            </div>
            {adminSubTab === 'sources' && (
              <P2Monitoring institution={institution} program={program} cohort={cohort} />
            )}
            {adminSubTab === 'policies' && (
              <P3AdminConfiguration institution={institution} program={program} request={request} />
            )}
            {(adminSubTab === 'access' || adminSubTab === 'readiness') && (
              <P5GovernanceAndReadiness
                institution={institution}
                program={program}
                cohort={cohort}
                request={request}
                activeSection={adminSubTab}
              />
            )}
            {adminSubTab === 'ai' && (
              <section className="co-card">
                <div className="co-card-head">
                  <div>
                    <span className="co-page-eyebrow">OPERATOR &amp; CONFIG ADMIN ACCESS</span>
                    <h2>Bounded AI Execution History &amp; Traces</h2>
                    <p className="co-page-subtitle">
                      Audited executions across Cohort Investigation, Learner Case Briefs, and Outcome Reviews. Diagnostic trace fields are gated by RBAC.
                    </p>
                  </div>
                  <button
                    className="co-btn-secondary"
                    type="button"
                    onClick={() => void refresh('admin', 'ai')}
                    disabled={loading}
                  >
                    Refresh Runs
                  </button>
                </div>

                {items ? (
                  items.length ? (
                    <div className="p1-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Run Handle</th>
                            <th>Capability</th>
                            <th>Trigger Rev</th>
                            <th>Status</th>
                            <th>AI Provider</th>
                            <th>Queued</th>
                            <th>Diagnostic View</th>
                          </tr>
                        </thead>
                        <tbody>
                          {items.map((item, i) => {
                            const row = item as Data
                            const rowId = typeof row.id === 'string' ? row.id : ''
                            const st = String(row.status ?? '')
                            const stCls =
                              st === 'validated' || st === 'completed'
                                ? 'co-pill-ok'
                                : st === 'fallback' || st === 'queued'
                                  ? 'co-pill-warn'
                                  : 'co-pill-danger'
                            return (
                              <tr key={rowId || i}>
                                <td className="co-handle">{shortHandle(row.id, 'RUN')}</td>
                                <td><strong>{humanizeCode(row.capability)}</strong></td>
                                <td>Rev #{String(row.trigger_revision ?? 1)}</td>
                                <td><span className={`co-pill ${stCls}`}>{humanizeCode(st)}</span></td>
                                <td>
                                  <span className={`co-pill ${row.provider_executed ? 'co-pill-info' : 'co-pill-neutral'}`}>
                                    {row.provider_executed ? 'Executed' : 'Fallback / Cached'}
                                  </span>
                                </td>
                                <td>{formatDateTime(row.queued_at)}</td>
                                <td>
                                  <button
                                    className="co-btn-secondary"
                                    type="button"
                                    disabled={!rowId || loading}
                                    onClick={() => void inspectAgentRun(rowId)}
                                  >
                                    Inspect Run →
                                  </button>
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <div className="co-empty-box">
                      No bounded AI executions recorded in this scope yet. Runs appear automatically when a cohort investigation, learner case brief, or outcome review executes.
                    </div>
                  )
                ) : (
                  <div className="co-empty-box">
                    Select an institution above and click Refresh Runs to view permitted execution history.
                  </div>
                )}

                {selectedRunDetail && (
                  <div className="co-attention-card" style={{ marginTop: 16 }}>
                    <div className="co-card-head" style={{ marginBottom: 8 }}>
                      <div>
                        <span className="co-page-eyebrow">RESTRICTED OPERATIONS VIEW</span>
                        <h3>Execution {shortHandle(selectedRunDetail.id, 'RUN')}</h3>
                      </div>
                      <button
                        className="co-btn-secondary"
                        type="button"
                        onClick={() => setSelectedRunDetail(null)}
                      >
                        Close
                      </button>
                    </div>
                    <div className="co-meta-strip">
                      <span><strong>Capability:</strong> {humanizeCode(selectedRunDetail.capability)}</span>
                      <span><strong>Status:</strong> {humanizeCode(selectedRunDetail.status)}</span>
                      <span><strong>AI Executed:</strong> {selectedRunDetail.provider_executed ? 'Yes' : 'Fallback / No'}</span>
                      <span><strong>Queued:</strong> {formatDateTime(selectedRunDetail.queued_at)}</span>
                    </div>
                    {selectedRunDetail.trace_visible === true ? (
                      <details open>
                        <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 600, color: 'var(--co-brand-teal)' }}>
                          Operator Diagnostic Trace Fields
                        </summary>
                        <pre className="p1-json" style={{ marginTop: 8 }}>{JSON.stringify(selectedRunDetail, null, 2)}</pre>
                      </details>
                    ) : (
                      <div className="co-banner co-banner-info" style={{ marginBottom: 0 }}>
                        <span>
                          Restricted diagnostic trace fields are hidden unless you hold Technical Operator or Configuration Administrator access.
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </section>
            )}
          </div>
        ) : tab === 'operations' ? (
          <ExecutiveOverview
            summary={record}
            findings={opsFindings}
            capacity={opsCapacity}
            outcomes={opsOutcomes}
            feedHealth={opsFeedHealth}
            programName={selectedProgObj?.name ?? ''}
            cohortName={selectedCohortObj ? `${selectedCohortObj.name} (${selectedCohortObj.academic_year})` : ''}
            loading={loading}
            onNavigateTab={nextTab => {
              setTab(nextTab)
              void refresh(nextTab)
            }}
            onNavigateAdminSources={() => {
              setTab('admin')
              setAdminSubTab('sources')
              void refresh('admin', 'sources')
            }}
            onOpenFinding={(fId, fRev) => {
              setTab('findings')
              setFindingId(fId)
              setFindingRevision(fRev)
              void loadMembersById(fId, fRev)
            }}
          />
        ) : tab === 'findings' ? (
          <BatchAlertsWorkspace
            findings={opsFindings}
            selectedFindingId={findingId}
            selectedFindingRevision={findingRevision}
            membersDetail={findingMembersDetail}
            programName={selectedProgObj?.name ?? ''}
            cohortName={selectedCohortObj ? `${selectedCohortObj.name} (${selectedCohortObj.academic_year})` : ''}
            loading={loading}
            onSelectFinding={(fId, fRev) => {
              void loadMembersById(fId, fRev)
            }}
            onPlanCapacity={(fId, fRev) => {
              setCapacityFindingId(fId)
              setCapacityFindingRev(fRev)
              setTab('capacity')
              void refresh('capacity')
            }}
            onOpenCase={targetCaseId => {
              setTab('cases')
              void inspectCase(targetCaseId)
            }}
            onOpenLearner={targetLearnerId => {
              setTab('learners')
              void refresh('learners')
              void openLearner360(targetLearnerId)
            }}
          />
        ) : tab === 'learners' ? (
          <LearnerDirectoryAndProfile
            institutions={availableInstitutions}
            institutionId={institution}
            learners={directoryLearners}
            cases={directoryCases}
            selectedLearnerId={selectedLearnerId}
            learnerProfile={learnerProfileDetail}
            learnerConsents={learnerProfileConsents}
            loading={loading}
            onRefresh={() => void refresh('learners')}
            onExportCsv={() => void exportLearners()}
            onSelectLearner={id => void openLearner360(id)}
            onCloseProfile={() => {
              setSelectedLearnerId('')
              setLearnerProfileDetail(null)
              setLearnerProfileConsents([])
            }}
            onOpenCase={targetCaseId => {
              setTab('cases')
              void inspectCase(targetCaseId)
            }}
          />
        ) : tab === 'cases' ? (
          <CounsellorCaseWorkspace
            cases={directoryCases}
            learners={directoryLearners}
            teams={asArray(opsCapacity?.teams)}
            currentUserId={currentUserId}
            selectedCaseDetail={selectedCaseDetail}
            casePlanDraft={casePlanDraft}
            loading={loading}
            canCreateCase={Boolean(authenticated && institution && program)}
            onSelectCase={targetCaseId => void inspectCase(targetCaseId)}
            onRefreshCases={() => void refresh('cases')}
            onCreateCase={handleCreateCase}
            onCaseAction={handleCaseAction}
            onPatchFollowUp={handlePatchFollowUp}
            onPrepareBrief={handlePrepareBrief}
            onSaveConsent={handleSaveConsent}
            onDraftPlan={handleDraftPlan}
            onApprovePlan={handleApprovePlan}
            onDispatchCommand={handleDispatchCommand}
          />
        ) : null}
      </main>
      <footer className="co-footer">
        <div className="co-footer-inner">
          <span>CohortOps · Academic Operations &amp; Learner Success Intelligence</span>
          <span>Read-only Academic CRM Intelligence Layer · Scoped RBAC Enforced</span>
        </div>
      </footer>
    </div>
  )
}
