'use client'
import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { request, useData, useAction, Loading } from './api'
import Classroom from '@/features/settings/sections/ClassroomSettingsSection'
type Preferences = {
  profile_id: string
  model_id: string
  automatic: boolean
  paused: boolean
  notify: boolean
  daily: number
  minutes: number
  weekend: number
  teaching: string
}
type Settings = {
  preferences: Preferences
  models: { profile_id: string; model_id: string; profile_name: string; model_name: string }[]
  used: number
  profile: string
}
export default function PreferencesPage() {
  const { data, error } = useData<Settings>('settings')
  if (!data) return <Loading error={error} />
  return <Editor data={data} />
}
function Editor({ data }: { data: Settings }) {
  const { t } = useTranslation()

  const [prefs, set] = useState(data.preferences),
    [profile, change] = useState(data.profile)
  const action = useAction()
  return (
    <article>
      <header>
        <small>{t('Personal study')}</small>
        <h1>{t('Settings')}</h1>
      </header>
      <form
        onSubmit={e => {
          e.preventDefault()
          void action.run(async () => {
            await request('settings', { preferences: prefs, profile }, 'PUT')
          }, 'Saved. Existing lectures stay out of the automatic queue.')
        }}
      >
        <h3>{t('Teaching model')}</h3>
        <label>
          {t('Provider and model')}
          <select
            required={prefs.automatic}
            value={data.models.findIndex(
              o => o.profile_id === prefs.profile_id && o.model_id === prefs.model_id
            )}
            onChange={e => {
              const m = data.models[Number(e.target.value)]
              set({ ...prefs, profile_id: m?.profile_id || '', model_id: m?.model_id || '' })
            }}
          >
            <option value={-1}>{t('Choose a configured model')}</option>
            {data.models.map((m, i) => (
              <option key={i} value={i}>
                {m.profile_name} · {m.model_name}
              </option>
            ))}
          </select>
        </label>
        <p>
          {t(
            'The selected provider receives lecture text, relevant study history and your questions. Use a provider that permits automated processing. Charges or usage limits may apply.'
          )}
        </p>
        <label>
          <input
            type="checkbox"
            checked={prefs.automatic}
            onChange={e => set({ ...prefs, automatic: e.target.checked })}
          />{' '}
          {t('Prepare new lectures automatically')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={prefs.paused}
            onChange={e => set({ ...prefs, paused: e.target.checked })}
          />{' '}
          {t('Pause the queue after the current lesson')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={prefs.notify}
            onChange={e => set({ ...prefs, notify: e.target.checked })}
          />{' '}
          {t('Notify me when notes are ready, 8 am to 10 pm')}
        </label>
        <label>
          {t('Daily preparation attempts (')}
          {data.used} {t('used today)')}
          <input
            type="number"
            required
            min={1}
            max={50}
            value={prefs.daily}
            onChange={e => set({ ...prefs, daily: Number(e.target.value) })}
          />
        </label>
        <p>
          {t(
            'Each section uses two model requests, one to draft and one to check sources and questions. Both count toward the daily limit, including retries. Unfinished work resumes after reset. Tutor questions, calendar extraction and Classroom sorting or indexing are separate.'
          )}
        </p>
        <h3>{t('Daily study time')}</h3>
        {(['minutes', 'weekend'] as const).map(k => (
          <label key={k}>
            {k === 'minutes' ? 'Weekdays' : 'Weekends'} {t('· minutes')}
            <input
              type="number"
              required
              min={5}
              max={720}
              value={prefs[k]}
              onChange={e => set({ ...prefs, [k]: Number(e.target.value) })}
            />
          </label>
        ))}
        <details>
          <summary>{t('Teaching style and personal memory')}</summary>
          <label>
            {t('Default teaching instructions')}
            <textarea
              required
              rows={9}
              value={prefs.teaching}
              onChange={e => set({ ...prefs, teaching: e.target.value })}
            />
          </label>
          <label>
            {t('How I learn')}
            <textarea rows={4} value={profile} onChange={e => change(e.target.value)} />
          </label>
        </details>
        <div className="actions">
          <button className="primary" disabled={action.busy}>
            {t('Save preferences')}
          </button>
          {action.feedback}
        </div>
      </form>
      <section id="classroom">
        <Classroom />
      </section>
    </article>
  )
}
