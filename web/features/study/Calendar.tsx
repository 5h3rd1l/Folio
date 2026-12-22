'use client'
import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import Link from 'next/link'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import {
  eventLabel,
  displayTitle,
  DateRow,
  request,
  useData,
  useAction,
  Loading,
  type Academic,
  type Dashboard,
} from './api'
type Agenda = { revision: number; items: Academic[] }
type Draft = { revision: number; entries: Academic[] }
const iso = (d: Date) =>
  [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, '0'),
    String(d.getDate()).padStart(2, '0'),
  ].join('-')
function blank(day: string): Academic {
  return {
    day,
    id: '',
    title: '',
    course: '',
    kind: 'exam',
    location: '',
    clock: '',
    source: 'Manual',
    coverage: '',
    tentative: false,
  }
}
export default function Calendar() {
  const { t } = useTranslation()

  const [month, move] = useState(() => new Date()),
    [draft, set] = useState<Draft>(),
    [selected, pick] = useState(() => iso(new Date())),
    [undo, remember] = useState<number>()
  const first = new Date(month.getFullYear(), month.getMonth(), 1)
  first.setDate(1 - ((first.getDay() + 6) % 7))
  const days = Array.from(
    { length: 42 },
    (_, i) => new Date(first.getFullYear(), first.getMonth(), first.getDate() + i)
  )
  const { data, error, refresh } = useData<Agenda>('agenda?start=' + iso(first))
  const { data: dashboard, refresh: replan } = useData<Dashboard>('today')
  const action = useAction()
  if (!data) return <Loading error={error} />
  const items = data.items.sort((a, b) => a.day.localeCompare(b.day))
  function shift(n: number) {
    move(new Date(month.getFullYear(), month.getMonth() + n, 1))
    pick('')
  }
  function modify(i: number, fields: Partial<Academic>) {
    if (draft)
      set({
        ...draft,
        entries: draft.entries.map((e, index) => (index === i ? { ...e, ...fields } : e)),
      })
  }
  async function save(batch: Draft) {
    const result = await request<{ revision: number; changed: string[] }>('agenda', batch)
    if (result.changed.length) remember(result.revision)
    set(undefined)
    pick(batch.entries[0].day)
    move(new Date(batch.entries[0].day + 'T12:00'))
    await Promise.all([refresh(), replan()])
  }
  return (
    <article>
      <header>
        <small>{t('Academic calendar · Asia/Karachi')}</small>
        <h1>{t('Calendar')}</h1>
        <a href="#add">{t('Import datesheet or update schedule ↓')}</a>
      </header>
      <div className="actions">
        <button aria-label={t('Previous month')} onClick={() => shift(-1)}>
          <ChevronLeft />
        </button>
        <strong>{month.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })}</strong>
        <button aria-label={t('Next month')} onClick={() => shift(1)}>
          <ChevronRight />
        </button>
        <button
          onClick={() => {
            move(new Date())
            pick(iso(new Date()))
          }}
        >
          {t('Today')}
        </button>
      </div>
      <div className="month">
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => (
          <small key={d}>{d}</small>
        ))}
        {days.map(d => {
          const day = iso(d),
            sessions = dashboard?.schedule?.find(d => d.day === day)?.tasks,
            events = items.filter(e => e.day <= day && (e.through || e.day) >= day)
          return (
            <button
              key={day}
              className={d.getMonth() === month.getMonth() ? '' : 'outside'}
              aria-current={day === iso(new Date()) ? 'date' : undefined}
              aria-pressed={selected === day}
              aria-label={[
                day,
                sessions?.length
                  ? t('{{n}} min study', {
                      n: sessions.reduce((total, task) => total + task.minutes, 0),
                    })
                  : '',
                ...events.map(e => eventLabel(e, dashboard?.courses)),
              ]
                .filter(Boolean)
                .join(', ')}
              onClick={() => pick(day === selected ? '' : day)}
            >
              {d.getDate()}
              {sessions?.length ? (
                <span className="planned">
                  {sessions.reduce((a, b) => a + b.minutes, 0)} {t('min study')}
                </span>
              ) : null}
              {events.slice(0, 2).map((e, i) => (
                <span key={i}>
                  {e.tentative ? '~ ' : ''}
                  {eventLabel(e, dashboard?.courses)}
                </span>
              ))}
            </button>
          )
        })}
      </div>
      <section>
        <h3>{selected || 'This month'}</h3>
        {dashboard?.schedule
          ?.find(d => d.day === selected)
          ?.tasks.map(task => (
            <Link
              className="line"
              key={task.id}
              href={'/lectures/' + task.id + (task.review ? '#practice' : '')}
            >
              <span>
                {task.course} · {displayTitle(task.title)}
                <small>{task.why}</small>
              </span>
              <small>
                {task.minutes} {t('min')}
              </small>
            </Link>
          ))}
        {items
          .filter(e =>
            selected
              ? e.day <= selected && (e.through || e.day) >= selected
              : e.day.slice(0, 7) === iso(month).slice(0, 7)
          )
          .map(e => (
            <div key={e.id + e.day}>
              <DateRow courses={dashboard?.courses} event={e} />
              <div className="actions">
                <small>
                  {e.through && e.through > e.day ? 'Until ' + e.through + ' · ' : ''}
                  {e.coverage} {e.source}
                </small>
                {e.editable && (
                  <button onClick={() => set({ revision: data.revision, entries: [e] })}>
                    {t('Edit')}
                  </button>
                )}
              </div>
            </div>
          ))}
        <button
          onClick={() => set({ revision: data.revision, entries: [blank(selected || iso(month))] })}
        >
          {t('+ Add a date')}
        </button>
      </section>
      <details>
        <summary>{t('Study plan · next two weeks')}</summary>
        {dashboard?.schedule
          ?.filter(day => day.tasks.length > 0)
          .map(day => (
            <div key={day.day}>
              <h3>{day.day}</h3>
              {day.tasks.map(task => (
                <Link
                  key={task.id}
                  className="line"
                  href={'/lectures/' + task.id + (task.review ? '#practice' : '')}
                >
                  <span>
                    {task.course} · {displayTitle(task.title)}
                    <small>
                      {task.course} · {task.why}
                    </small>
                  </span>
                  <small>
                    {task.minutes} {t('min')}
                  </small>
                </Link>
              ))}
            </div>
          ))}
      </details>
      <section id="add">
        <h3>{t('Tell your tutor')}</h3>
        <form
          onSubmit={e => {
            e.preventDefault()
            const body = String(new FormData(e.currentTarget).get('message'))
            void action.run(async () => {
              const found = await request<Draft>('agenda/interpret', { body })
              const event = found.entries[0]
              const exact =
                event?.course &&
                !event.tentative &&
                (/\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i.test(
                  body
                ) ||
                  body.includes(event.day)) &&
                !/\?|maybe|possibly|unsure|rough|tentative/i.test(body)
              const conflict = dashboard?.events.some(
                e =>
                  e.course === event?.course &&
                  e.kind === event?.kind &&
                  e.id !== event?.id &&
                  e.title.toLowerCase() === event?.title.toLowerCase()
              )
              if (found.entries.length === 1 && exact && !conflict) {
                await save(found)
              } else set(found)
            })
          }}
        >
          <textarea
            aria-label={t('Exam or schedule change')}
            required
            name="message"
            placeholder={t('My AI midterm moved to 18 December at 9 am. It covers lectures 1–8.')}
          />
          <div className="actions">
            <button className="primary" disabled={action.busy}>
              {t('Update schedule')}
            </button>
            <label>
              {t('Import a datesheet')}
              <input
                type="file"
                accept=".pdf,.txt,.docx,.png,.jpg,.jpeg"
                disabled={action.busy}
                onChange={e => {
                  const f = e.target.files?.[0]
                  if (!f) return
                  const form = new FormData()
                  form.append('file', f)
                  void action.run(async () => set(await request<Draft>('agenda/document', form)))
                  e.target.value = ''
                }}
              />
            </label>
          </div>
          <p>
            {t(
              'Text is sent to your chosen model. One clear date is saved immediately with undo. Review imported datesheets before saving. Tentative windows guide planning from their first day.'
            )}
          </p>
        </form>
      </section>
      {draft && (
        <form
          onSubmit={e => {
            e.preventDefault()
            void action.run(() => save(draft), 'Calendar updated. Today will use these dates.')
          }}
        >
          <h2>{t('Review dates')}</h2>
          {draft.entries.map((e, i) => (
            <fieldset key={i}>
              <legend>
                {e.id ? 'Update' : 'Add'} · {e.source}
              </legend>
              <label>
                {t('Title')}
                <input
                  required
                  value={eventLabel(e, dashboard?.courses)}
                  onChange={ev => modify(i, { title: ev.target.value })}
                />
              </label>
              <label>
                {t('Course')}
                <select value={e.course} onChange={ev => modify(i, { course: ev.target.value })}>
                  <option value="">{t('Whole semester')}</option>
                  {dashboard?.courses.map(c => (
                    <option key={c.id} value={c.id}>
                      {c.name} {c.section}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t('Event')}
                <select value={e.kind} onChange={ev => modify(i, { kind: ev.target.value })}>
                  {['exam', 'quiz', 'deadline', 'holiday', 'other'].map(k => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                {t('Start')}
                <input
                  type="date"
                  required
                  value={e.day}
                  onChange={ev => modify(i, { day: ev.target.value })}
                />
              </label>
              {!e.clock && (
                <label>
                  {t('Through')}
                  <input
                    type="date"
                    min={e.day}
                    value={e.through || ''}
                    onChange={ev => modify(i, { through: ev.target.value || null })}
                  />
                </label>
              )}
              <label>
                {t('Time')}
                <input
                  type="time"
                  value={e.clock}
                  onChange={ev => modify(i, { clock: ev.target.value })}
                />
              </label>
              <label>
                {t('Location')}
                <input
                  value={e.location}
                  onChange={ev => modify(i, { location: ev.target.value })}
                />
              </label>
              <label>
                {t('Coverage')}
                <input
                  placeholder={t('Lectures 1–8 except 4')}
                  value={e.coverage}
                  onChange={ev => modify(i, { coverage: ev.target.value })}
                />
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={e.tentative}
                  onChange={ev => modify(i, { tentative: ev.target.checked })}
                />{' '}
                {t('Tentative')}
              </label>
              {draft.entries.length > 1 && (
                <button
                  type="button"
                  onClick={() =>
                    set({ ...draft, entries: draft.entries.filter((_, n) => n !== i) })
                  }
                >
                  {t('Skip this date')}
                </button>
              )}
            </fieldset>
          ))}
          <div className="actions">
            <button className="primary" disabled={action.busy}>
              {t('Save dates')}
            </button>
            <button type="button" onClick={() => set(undefined)}>
              {t('Cancel')}
            </button>
          </div>
        </form>
      )}
      {undo && (
        <button
          onClick={() =>
            action.run(async () => {
              await request('agenda/undo/' + undo, {})
              remember(undefined)
              await Promise.all([refresh(), replan()])
            }, 'Previous dates restored.')
          }
        >
          {t('Undo update')}
        </button>
      )}
      <div className="feedback">{action.feedback}</div>
    </article>
  )
}
