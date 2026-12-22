'use client'
import { useTranslation } from 'react-i18next'
import { useEffect, useRef, useState } from 'react'
import { useParams } from 'next/navigation'
import Link from 'next/link'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { StartLesson } from './KnowledgeMap'
import {
  displayTitle,
  Loading,
  request,
  useAction,
  useData,
  fileUrl,
  type Lecture,
  type Session,
} from './api'

type Detail = Lecture & {
  subject: { id: string; name: string; knowledge_base: string }
  session: Session | null
  origin: { url?: string; available?: boolean }
  revision: string
  notes: string
  suggested: string
  question: string
  awaiting_review: boolean
  sections_done: number
  sections_total: number
  as_of: number
  steps: { id: number; concept: string; question: string; kind: 'guided' | 'transfer' }[]
  events: { kind: string; body: string; stamp: number }[]
  related: { id: string; title: string; subject: string; shared: string[] }[]
  checks: { concept: string; question: string; attempts: number; result: string; due: number }[]
}
function Markdown({ value }: { value: string }) {
  return (
    <MarkdownRenderer
      content={value}
      allowHtml={false}
      enableImages={false}
      enableMermaid={false}
    />
  )
}
function readingRange(main: HTMLElement) {
  const note = main.querySelector('.prose-note')
  if (!note) return 0
  return Math.max(
    0,
    note.getBoundingClientRect().bottom -
      main.getBoundingClientRect().top +
      main.scrollTop -
      main.clientHeight
  )
}

function SourceText({ path }: { path: string }) {
  const { data, error } = useData<{ text: string }>(path)
  if (!data) return <Loading error={error} />
  return <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{data.text}</p>
}

export default function Reader() {
  const { t } = useTranslation()

  const { id } = useParams<{ id: string }>()
  const path = 'lectures/' + id
  const { data, error, refresh } = useData<Detail>(path)
  const [draft, edit] = useState<{ body: string; revision: string }>(),
    [page, show] = useState(0),
    [section, setSection] = useState(false),
    [excerpt, select] = useState(''),
    [mode, setMode] = useState<'ask' | 'attempt' | 'step'>('ask')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const source = useRef<HTMLDialogElement>(null)
  const progress = useRef<HTMLProgressElement>(null)
  const [topic, choose] = useState('')
  const action = useAction(),
    loaded = useRef(false),
    thread = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (page > 0) source.current?.showModal()
  }, [page])
  const pending = data?.state === 'queued' || data?.state === 'preparing'
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(
      () => {
        if (!document.hidden) void refresh()
      },
      data?.state === 'queued' && data.error ? 30000 : 5000
    )
    return () => clearInterval(timer)
  }, [pending, refresh, data?.state, data?.error])
  useEffect(() => {
    if (!data || loaded.current) return
    const main = document.getElementById('study-content')!
    const timer = setTimeout(() => {
      loaded.current = true
      if (location.hash === '#practice') {
        document.getElementById('practice')?.scrollIntoView()
        setMode('attempt')
      } else main.scrollTop = readingRange(main) * data.position
    }, 150)
    return () => clearTimeout(timer)
  }, [data])
  useEffect(() => {
    const el = document.getElementById('study-content')!
    let timer: number | undefined
    let position: number | undefined
    function save() {
      if (position !== undefined) void request(path + '/activity', { position }).catch(() => {})
      position = undefined
    }
    function scroll() {
      const range = readingRange(el)
      if (!loaded.current || !range || el.scrollTop > range + el.clientHeight * 0.8) return
      position = Math.min(1, Math.max(0, el.scrollTop / range))
      if (progress.current) progress.current.value = position
      clearTimeout(timer)
      timer = window.setTimeout(save, 700)
    }
    el.addEventListener('scroll', scroll)
    return () => {
      el.removeEventListener('scroll', scroll)
      clearTimeout(timer)
      save()
    }
  }, [path])
  if (!data) return <Loading error={error} />
  const scheduled = data.checks
    .filter(c => c.due && c.due <= data.as_of)
    .sort((a, b) => a.due - b.due)[0]
  const check =
    data.checks.find(c => c.concept === topic) ??
    scheduled ??
    data.checks.find(c => c.concept === data.session?.revisit[0]?.concept) ??
    data.checks.find(c => !c.attempts) ??
    data.checks[0]
  const step = data.steps.find(s => s.concept === (check?.concept ?? ''))
  const target = JSON.stringify([
    id,
    mode,
    mode === 'step'
      ? step?.id
      : mode === 'attempt'
        ? [check?.concept, check?.question ?? data.question]
        : null,
  ])
  const headings = [
    ...data.notes
      .replace(/^(?:```|~~~)[^\n]*\n[\s\S]*?^(?:```|~~~)\s*$/gm, '')
      .matchAll(/^#{1,3}\s+(.+)$/gm),
  ].map(m => m[1])
  const url = fileUrl(data.course, data.path)
  const pdf = data.path.toLowerCase().endsWith('.pdf')
  function prepare() {
    void action.run(async () => {
      await request(path + '/prepare', {})
      await refresh()
    })
  }
  function discuss(message: string, kind: string) {
    void action.run(async () => {
      if (check) choose(check.concept)
      await request(path + '/discussion', {
        message,
        mode: kind,
        step_id: kind === 'step' ? step?.id : undefined,
        excerpt,
        concept: check?.concept,
        question: check?.question,
      })
      if (kind !== 'hint') {
        select('')
        setAnswers(prev => ({ ...prev, [target]: '' }))
        if (kind === 'step') setMode(step?.kind === 'guided' ? 'attempt' : 'ask')
      }
      await refresh()
      setTimeout(() => thread.current?.lastElementChild?.scrollIntoView({ block: 'center' }), 100)
    })
  }
  return (
    <article className="reader">
      <header>
        <Link href={'/courses/' + data.course}>{t('← Back to course')}</Link>
        <h1>{displayTitle(data.title)}</h1>
        <div className="actions">
          <a href={url} target="_blank" rel="noreferrer">
            {t('Original ↗')}
          </a>
          {data.ready && (
            <>
              <span>
                {data.minutes} {t('min read')}
              </span>
              <button onClick={() => edit({ body: data.notes, revision: data.revision })}>
                {t('Edit notes')}
              </button>
              <button disabled={pending || action.busy} onClick={prepare}>
                {t('Regenerate')}
              </button>
            </>
          )}
        </div>
      </header>
      <StartLesson course={data.subject} title={data.title} />
      {data.origin?.available === false ? (
        <p>{t('Removed from Classroom. Your local copy is preserved.')}</p>
      ) : (
        data.origin?.url?.startsWith('https://classroom.google.com/') && (
          <a href={data.origin.url} target="_blank" rel="noreferrer">
            {t('Open Classroom post ↗')}
          </a>
        )
      )}
      {data.state === 'changed' && (
        <p role="alert">
          {t(
            'The source changed. Your previous notes are preserved. Prepare a new version to compare.'
          )}
        </p>
      )}
      {pending && (
        <p role="status">
          {data.awaiting_review
            ? data.state === 'queued'
              ? t('Waiting for source review')
              : t('Checking sources and practice questions')
            : t('Notes') + ' ' + data.state}{' '}
          {data.sections_total > 0 &&
            t('· {{done}} of {{total}} sections reviewed', {
              done: data.sections_done,
              total: data.sections_total,
            })}
          {t('. Preparation respects the pause and daily limit in')}{' '}
          <Link href="/courses/preferences">{t('Settings')}</Link>.
        </p>
      )}
      {data.error && <p role="alert">{data.error}</p>}
      {data.suggested && (
        <details>
          <summary>{t('Compare the new version')}</summary>
          <Markdown value={data.suggested} />
          <button onClick={() => edit({ body: data.suggested, revision: data.revision })}>
            {t('Use as draft')}
          </button>
        </details>
      )}
      {data.notes && !draft && (
        <div className="jump">
          {headings.length > 1 ? (
            <select
              aria-label={t('Jump to section')}
              value=""
              onChange={e => {
                const title = document.querySelectorAll<HTMLElement>('.prose-note :is(h1,h2,h3)')[
                  Number(e.target.value)
                ]
                if (title) {
                  title.tabIndex = -1
                  title.focus({ preventScroll: true })
                  title.scrollIntoView()
                }
              }}
            >
              <option value="" disabled>
                {t('In this lecture')}
              </option>
              {headings.map((heading, i) => (
                <option key={i} value={i}>
                  {heading}
                </option>
              ))}
            </select>
          ) : (
            <button onClick={() => document.getElementById('study-content')?.scrollTo(0, 0)}>
              {t('Back to notes')}
            </button>
          )}
          <button
            onClick={() => {
              document.getElementById('practice')?.scrollIntoView()
              setMode(data.question ? 'attempt' : 'ask')
            }}
          >
            {data.question ? t('Practice ↓') : t('Ask tutor ↓')}
          </button>
          <progress
            aria-label={t('Reading position')}
            ref={progress}
            max={1}
            value={data.position}
          />
        </div>
      )}
      {draft ? (
        <section>
          <textarea
            className="edit"
            aria-label={t('Edit notes')}
            value={draft.body}
            onChange={e => edit({ ...draft, body: e.target.value })}
          />
          <div className="actions">
            <button
              className="primary"
              disabled={action.busy}
              onClick={() =>
                action.run(async () => {
                  await request(path + '/notes', draft, 'PUT')
                  edit(undefined)
                  await refresh()
                })
              }
            >
              {t('Save notes')}
            </button>
            <button onClick={() => edit(undefined)}>{t('Cancel')}</button>
          </div>
        </section>
      ) : data.notes ? (
        <div
          className="prose-note"
          onMouseUp={() => {
            const selected = window.getSelection()?.toString().trim()
            if (selected) select(selected.slice(0, 3000))
          }}
          onClick={e => {
            const a = (e.target as Element).closest('a')
            const href = a?.getAttribute('href')
            const target = href?.match(/^#(source|section)-(\d+)$/)
            if (target) {
              e.preventDefault()
              setSection(target[1] === 'section')
              show(Number(target[2]))
            }
          }}
        >
          <Markdown
            value={data.notes
              .replace(/\[p\.\s*(\d+)\]/gi, '[p. $1](#source-$1)')
              .replace(/\[section\s*(\d+)\]/gi, '[Section $1](#section-$1)')}
          />
        </div>
      ) : (
        <section className="focus">
          <h2>{t('Read the original or prepare a lesson')}</h2>
          <p>
            {t('Preparation sends the lecture text and relevant memory to your')}{' '}
            <Link href="/courses/preferences">{t('selected teaching model')}</Link>
            {t(
              '. Each section takes one draft and one review attempt. Both count toward your daily limit.'
            )}
          </p>
          {!pending && (
            <button className="primary" disabled={action.busy} onClick={prepare}>
              {t('Prepare notes')}
            </button>
          )}{' '}
          <button onClick={() => edit({ body: '', revision: data.revision })}>
            {t('Write my own')}
          </button>
        </section>
      )}
      {page > 0 && (
        <dialog
          ref={source}
          className="source"
          aria-label={t('Original material')}
          onClose={() => show(0)}
        >
          <div className="actions">
            <strong>
              {section ? t('Section') : t('Source ·')} {page}
            </strong>
            <button onClick={() => source.current?.close()}>{t('Close')}</button>
          </div>
          {section && <SourceText key={page} path={path + '/sections/' + page} />}
          {pdf ? (
            <iframe title={t('Original slide')} src={url + '#page=' + page} />
          ) : (
            <a href={url}>{t('Open original document')}</a>
          )}
        </dialog>
      )}
      {excerpt && (
        <button
          className="selection"
          onClick={() => {
            setMode('ask')
            document.getElementById('ask')?.focus()
          }}
        >
          {t('Ask about selected text ↓')}
        </button>
      )}
      {data.related.length > 0 && (
        <section>
          <h3>{t('Related lectures')}</h3>
          {data.related.map(r => (
            <Link className="line" key={r.id} href={'/lectures/' + r.id}>
              {r.subject} · {r.title} — {r.shared.join(', ')}
            </Link>
          ))}
        </section>
      )}
      <section id="practice">
        {data.question && (
          <>
            <small>{t('Try it yourself')}</small>
            {check && (
              <>
                {data.checks.length > 1 && (
                  <label>
                    {t('Practice topic')}
                    <select
                      disabled={action.busy}
                      value={check.concept}
                      onChange={e => {
                        choose(e.target.value)
                        setMode('attempt')
                      }}
                    >
                      {data.checks.map(c => (
                        <option key={c.concept} value={c.concept}>
                          {c.concept} · {c.result}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {(data.checks.length === 1 || check.attempts > 0) && (
                  <p>
                    {check.concept} ·{' '}
                    {check.attempts
                      ? `Last attempt ${check.result} · Review ${new Date(check.due * 1000).toLocaleDateString()}`
                      : 'Untried'}
                  </p>
                )}
              </>
            )}
            <h2>{check?.question ?? data.question}</h2>
            <div className="actions">
              <button
                onClick={() => {
                  setMode('attempt')
                  document.getElementById('ask')?.focus()
                }}
              >
                {t('Try an answer')}
              </button>
              <button
                disabled={action.busy || mode === 'step'}
                onClick={() => discuss('Give me a hint', 'hint')}
              >
                {t('Give me a hint')}
              </button>
            </div>
          </>
        )}
        <div ref={thread}>
          {data.events
            .filter(e => e.kind !== 'read')
            .map(e => (
              <div key={e.stamp} className="turn">
                <small>{e.kind}</small>
                <Markdown value={e.body} />
              </div>
            ))}
        </div>
        {step && (
          <div className="turn">
            <small>
              {step.kind === 'guided' ? t('Try a smaller step') : t('Apply it in a new situation')}{' '}
              · {t('Optional practice')}
            </small>
            <p>{step.question}</p>
            <button
              disabled={action.busy}
              onClick={() => {
                setMode(mode === 'step' ? 'attempt' : 'step')
                document.getElementById('ask')?.focus()
              }}
            >
              {mode === 'step' ? 'Back to original question' : 'Try this exercise'}
            </button>
          </div>
        )}
        <form
          onSubmit={e => {
            e.preventDefault()
            const form = e.currentTarget
            const message = String(new FormData(form).get('question')).trim()
            if (message) discuss(message, mode)
          }}
        >
          {excerpt && (
            <p>
              {excerpt.slice(0, 120)}…{' '}
              <button type="button" onClick={() => select('')}>
                {t('Clear selection')}
              </button>
            </p>
          )}
          <label>
            {mode === 'attempt'
              ? 'Original question · ' + (check?.question ?? data.question)
              : mode === 'step'
                ? 'Your exercise answer'
                : 'Ask about this lecture'}
            <textarea
              value={answers[target] ?? ''}
              onChange={e => setAnswers({ ...answers, [target]: e.target.value })}
              readOnly={action.busy}
              id="ask"
              name="question"
              required
              maxLength={5000}
              placeholder={
                mode === 'ask'
                  ? 'How would this work in real life?'
                  : 'Explain it in your own words…'
              }
            />
          </label>
          <div className="actions">
            <button disabled={action.busy} className="primary">
              {mode === 'ask' ? 'Ask tutor' : mode === 'step' ? 'Check exercise' : 'Check answer'}
            </button>
            {mode !== 'ask' && (
              <button type="button" onClick={() => setMode('ask')}>
                {t('Back to discussion')}
              </button>
            )}
          </div>
        </form>
      </section>
      {data.session && (
        <section>
          <h3>{t('Session recap')}</h3>
          <small>{new Date(data.session.stamp * 1000).toLocaleString()}</small>
          <p>
            {data.session.read && t('Marked read · ')}
            {t(
              '{{correct}} correct in {{attempts}} attempts · {{hints}} hints · {{questions}} questions',
              data.session
            )}
          </p>
          {!!data.session.topics.length && <p>{data.session.topics.join(' · ')}</p>}
          {data.session.revisit
            .filter(r => r.misconception)
            .map(r => (
              <p key={r.concept}>
                {t('Possible misunderstanding')} · {r.concept} {r.misconception}
              </p>
            ))}
          <p>{data.session.next_step}</p>
        </section>
      )}
      <div className="actions">
        {data.finished ? (
          <span>{t('✓ Read · Your next lesson is on Today')}</span>
        ) : (
          <button
            disabled={action.busy}
            onClick={() =>
              action.run(async () => {
                await request(path + '/activity', { position: 1, finish: true })
                await refresh()
              }, 'Reading recorded. Practice is tracked separately.')
            }
          >
            {t('Mark as read')}
          </button>
        )}
        <Link href="/chat">{t('Open chat →')}</Link>
      </div>
      <div className="feedback">{action.feedback}</div>
    </article>
  )
}
