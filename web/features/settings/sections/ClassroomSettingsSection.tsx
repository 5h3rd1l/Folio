'use client'

import { useCallback, useEffect, useState } from 'react'
import { Check, ExternalLink, Loader2, RefreshCw, Upload } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { apiFetch, apiUrl } from '@/lib/api'
import { SettingRow, SettingSection, SettingsPageHeader } from '@/components/settings/shared'

interface Course {
  id: string
  name: string
  section: string
  followed: boolean
}

interface SyncResult {
  courses_synced: number
  files_downloaded: number
  files_skipped: number
  files_indexing: number
  files_sorted: number
  errors: string[]
}

export default function ClassroomSettingsPage() {
  const { t } = useTranslation()
  const [authenticated, setAuthenticated] = useState(false)
  const [hasClient, setHasClient] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [courses, setCourses] = useState<Course[]>([])
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [savingCourses, setSavingCourses] = useState(false)
  const [removedNotice, setRemovedNotice] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [lastSync, setLastSync] = useState<SyncResult | null>(null)

  const checkStatus = useCallback(async () => {
    try {
      const res = await apiFetch(apiUrl('/api/classroom/status'))
      const data = await res.json()
      setHasClient(Boolean(data.has_client))
      setAuthenticated(Boolean(data.authenticated))
      if (data.authenticated) {
        const coursesRes = await apiFetch(apiUrl('/api/classroom/courses'))
        const coursesData = await coursesRes.json()
        const list: Course[] = coursesData.courses || []
        setCourses(list)
        setSelected(new Set(list.filter(course => course.followed).map(course => course.id)))
      }
    } catch {
      setAuthenticated(false)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    checkStatus()
  }, [checkStatus])

  const handleClientFile = useCallback(
    async (file: File) => {
      setError(null)
      try {
        const res = await apiFetch(apiUrl('/api/classroom/client'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: await file.text(),
        })
        if (!res.ok) throw new Error((await res.json()).detail)
        setHasClient(true)
      } catch (err) {
        setError(t('Could not use that file: {{message}}', { message: (err as Error).message }))
      }
    },
    [t]
  )

  const handleLogin = useCallback(async () => {
    setError(null)
    // Opened synchronously with the click so popup blockers allow it.
    const popup = window.open('', 'google-signin', 'width=500,height=650')
    try {
      const res = await apiFetch(apiUrl('/api/classroom/login'))
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail)
      if (popup) popup.location.href = data.auth_url
      else window.location.assign(data.auth_url)
      const started = Date.now()
      const poll = window.setInterval(async () => {
        const status = await (await apiFetch(apiUrl('/api/classroom/status'))).json()
        if (status.authenticated || Date.now() - started > 180_000) {
          window.clearInterval(poll)
          checkStatus()
        }
      }, 2000)
    } catch (err) {
      popup?.close()
      setError(t('Sign-in failed: {{message}}', { message: (err as Error).message }))
    }
  }, [checkStatus, t])

  const handleLogout = useCallback(async () => {
    await apiFetch(apiUrl('/api/classroom/logout'), { method: 'POST' })
    setAuthenticated(false)
    setCourses([])
  }, [])

  const followed = courses.filter(course => course.followed)
  const selectionChanged =
    selected.size !== followed.length || followed.some(course => !selected.has(course.id))

  const toggleCourse = useCallback((id: string) => {
    setSelected(previous => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }, [])

  const handleSaveCourses = useCallback(async () => {
    setSavingCourses(true)
    setError(null)
    try {
      const res = await apiFetch(apiUrl('/api/classroom/followed'), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ course_ids: [...selected] }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail)
      const saved = new Set<string>(data.followed)
      setCourses(previous =>
        previous.map(course => ({ ...course, followed: saved.has(course.id) }))
      )
      setRemovedNotice(
        data.removed?.length
          ? t('Archived {{count}} course(s) you no longer follow: {{names}}', {
              count: data.removed.length,
              names: data.removed.join(', '),
            })
          : null
      )
      if (data.errors?.length) setError(data.errors.join('\n'))
    } catch (err) {
      setError(t('Could not save your courses: {{message}}', { message: (err as Error).message }))
    } finally {
      setSavingCourses(false)
    }
  }, [selected, t])

  const handleSync = useCallback(async () => {
    setSyncing(true)
    try {
      const res = await apiFetch(apiUrl('/api/classroom/sync'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail)
      setLastSync(data as SyncResult)
    } catch (err) {
      setError(t('Sync failed: {{message}}', { message: (err as Error).message }))
    } finally {
      setSyncing(false)
    }
  }, [t])

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    )
  }

  return (
    <div className="space-y-8">
      <SettingsPageHeader
        title={t('Google Classroom')}
        description={t(
          'Connect your Google Classroom account to sync each course into its own folder.'
        )}
      />

      {error && (
        <p
          role="alert"
          className="rounded-md border border-destructive/40 px-4 py-3 text-sm text-destructive"
        >
          {error}
        </p>
      )}

      <SettingSection title={t('Connection')}>
        {!hasClient && (
          <SettingRow
            title={t('OAuth client')}
            description={t(
              'Upload the client_secret_*.json of a Desktop app client from Google Cloud Console'
            )}
            control={
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-input bg-background px-4 py-2 text-sm hover:bg-accent">
                <Upload className="h-4 w-4" />
                {t('Upload file')}
                <input
                  type="file"
                  accept="application/json,.json"
                  className="sr-only"
                  onChange={e => {
                    const file = e.target.files?.[0]
                    if (file) handleClientFile(file)
                    e.target.value = ''
                  }}
                />
              </label>
            }
          />
        )}
        <SettingRow
          title={t('Google account')}
          description={
            authenticated
              ? t('Signed in. Folio can read your courses and their materials.')
              : t('Sign in with the Google account you use for Classroom')
          }
          control={
            <>
              {authenticated ? (
                <button
                  onClick={handleLogout}
                  className="rounded-md border border-input bg-background px-4 py-2 text-sm hover:bg-accent"
                >
                  {t('Sign out')}
                </button>
              ) : (
                <button
                  onClick={handleLogin}
                  disabled={!hasClient}
                  className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                >
                  <ExternalLink className="h-4 w-4" />
                  {t('Sign in with Google')}
                </button>
              )}
            </>
          }
        />
      </SettingSection>

      {authenticated && (
        <>
          <SettingSection title={t('This semester')}>
            <p className="pb-3 text-sm text-muted-foreground">
              {t(
                'Choose your current courses. Unchecking archives a course and preserves downloaded files, notes and history. Select it again to restore it.'
              )}
            </p>
            {removedNotice && (
              <p role="status" className="pb-3 text-sm text-muted-foreground">
                {removedNotice}
              </p>
            )}
            {courses.length === 0 ? (
              <p className="py-2 text-sm text-muted-foreground">{t('No active courses found.')}</p>
            ) : (
              <div className="space-y-2">
                {courses.map(course => {
                  const isSelected = selected.has(course.id)
                  return (
                    <button
                      key={course.id}
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => toggleCourse(course.id)}
                      className={`flex w-full items-center justify-between rounded-md border px-4 py-3 text-left transition-colors ${
                        isSelected
                          ? 'border-primary bg-primary/10'
                          : 'border-border hover:bg-accent'
                      }`}
                    >
                      <span>
                        <span className="block text-sm font-medium">{course.name}</span>
                        {course.section && (
                          <span className="block text-xs text-muted-foreground">
                            {course.section}
                          </span>
                        )}
                      </span>
                      {isSelected && <Check className="h-4 w-4 shrink-0 text-primary" />}
                    </button>
                  )
                })}
              </div>
            )}
            {selectionChanged && (
              <div className="flex items-center justify-end gap-3 pt-3">
                <span className="text-xs text-muted-foreground">
                  {t('{{count}} selected', { count: selected.size })}
                </span>
                <button
                  type="button"
                  onClick={handleSaveCourses}
                  disabled={savingCourses}
                  className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                >
                  {savingCourses && <Loader2 className="h-4 w-4 animate-spin" />}
                  {t('Save courses')}
                </button>
              </div>
            )}
          </SettingSection>

          <CompanionSettings />
          <SettingSection title={t('Sync')}>
            <SettingRow
              title={t('Sync materials')}
              description={
                followed.length
                  ? t('Download new materials from the {{count}} courses you follow', {
                      count: followed.length,
                    })
                  : t("Choose this semester's courses above first")
              }
              control={
                <>
                  <button
                    onClick={handleSync}
                    disabled={syncing || followed.length === 0 || selectionChanged}
                    className="inline-flex items-center gap-2 rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                  >
                    {syncing ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <RefreshCw className="h-4 w-4" />
                    )}
                    {syncing ? t('Syncing…') : t('Sync now')}
                  </button>
                </>
              }
            />

            {lastSync && (
              <div className="rounded-md border bg-muted/50 p-4 text-sm">
                <p>
                  {t(
                    'Synced {{courses}} course(s): {{downloaded}} new file(s), {{skipped}} already up to date.',
                    {
                      courses: lastSync.courses_synced,
                      downloaded: lastSync.files_downloaded,
                      skipped: lastSync.files_skipped,
                    }
                  )}
                </p>
                {lastSync.files_sorted > 0 && (
                  <p className="mt-1 text-muted-foreground">
                    {t(
                      'Sorted {{count}} file(s) into Books, Lecture Slides, Quizzes & Assignments, Scheme of Studies and Extras.',
                      { count: lastSync.files_sorted }
                    )}
                  </p>
                )}
                {lastSync.files_indexing > 0 && (
                  <p className="mt-1 text-muted-foreground">
                    {t(
                      'Indexing {{count}} file(s) into the course knowledge bases. Track progress in the Knowledge Center.',
                      { count: lastSync.files_indexing }
                    )}
                  </p>
                )}
                {lastSync.errors.length > 0 && (
                  <div className="mt-2 text-destructive">
                    <p className="font-medium">{t('Errors:')}</p>
                    <ul className="list-disc pl-4">
                      {lastSync.errors.map((e, i) => (
                        <li key={i}>{e}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </SettingSection>
        </>
      )}
    </div>
  )
}

interface CompanionState {
  available: boolean
  enabled: boolean
  connected: boolean
  label?: string
  status?: string
  last?: string
}

function CompanionSettings() {
  const { t } = useTranslation()
  const [state, setState] = useState<CompanionState>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch(apiUrl('/api/classroom/companion'))
      if (!response.ok) throw new Error(t('Unable to read companion status.'))
      setState(await response.json())
      setError('')
    } catch (err) {
      setError((err as Error).message)
    }
  }, [t])

  useEffect(() => {
    void refresh()
    window.addEventListener('focus', refresh)
    const timer = state?.enabled ? window.setInterval(refresh, 30000) : undefined
    return () => {
      window.removeEventListener('focus', refresh)
      window.clearInterval(timer)
    }
  }, [refresh, state?.enabled])

  async function act(action: 'connect' | 'start' | 'stop') {
    const popup =
      action === 'connect' ? window.open('', 'gmail-consent', 'width=500,height=650') : null
    setBusy(true)
    setError('')
    try {
      const response = await apiFetch(apiUrl('/api/classroom/companion/' + action), {
        method: 'POST',
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail)
      if (action === 'connect') {
        if (!popup) throw new Error(t('Allow popups to connect Gmail.'))
        popup.location.href = data.auth_url
      } else setState(data)
    } catch (err) {
      popup?.close()
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const button =
    'rounded-md border border-input px-3 py-2 text-sm hover:bg-accent disabled:opacity-50'
  return (
    <SettingSection title={t('Automatic Classroom sync')}>
      <div className="space-y-3 text-sm">
        {error && <p role="alert">{error}</p>}
        {state && !state.available && (
          <p>
            {t(
              'Off. Requires a local single-user backend, a Gmail label and Google Cloud Pub/Sub. See docs-for-dev/CLASSROOM_COMPANION.md for setup.'
            )}
          </p>
        )}
        {state?.available && (
          <>
            <p>
              {t(
                'Watch Gmail label “{{label}}” while the backend runs. Google grants mailbox-wide metadata and Pub/Sub access. This feature reads labels and change signals only. No email bodies are read.',
                { label: state.label }
              )}
            </p>
            <p>
              {t(
                'Starting checks all followed courses now, on notifications and every six hours. Sorting and indexing may use paid models. Stopping removes the local companion login.'
              )}
            </p>
            <p role="status">
              {state.status}{' '}
              {state.last &&
                t('Last sync: {{time}}', { time: new Date(state.last).toLocaleString() })}
            </p>
            <div className="flex flex-wrap gap-2">
              {!state.connected && (
                <button className={button} disabled={busy} onClick={() => act('connect')}>
                  {t('Authorize Gmail and Pub/Sub')}
                </button>
              )}
              {state.connected && !state.enabled && (
                <button className={button} disabled={busy} onClick={() => act('start')}>
                  {t('Start automatic sync')}
                </button>
              )}
              {(state.connected || state.enabled) && (
                <button className={button} disabled={busy} onClick={() => act('stop')}>
                  {t('Stop and disconnect')}
                </button>
              )}
              <button className={button} disabled={busy} onClick={refresh}>
                {t('Refresh status')}
              </button>
            </div>
          </>
        )}
      </div>
    </SettingSection>
  )
}
