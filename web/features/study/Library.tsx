'use client'
import { useTranslation } from 'react-i18next'
import { useParams } from 'next/navigation'
import Link from 'next/link'
import { useState } from 'react'
import { Check, Circle, CircleDot } from 'lucide-react'
import { displayTitle, Loading, request, useAction, useData, type Subject } from './api'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'

type Detail = Subject & {
  memory: string
  teachingRevision: string
  teaching: string
  links: { title: string; url: string }[]
}
export function Course() {
  const { t } = useTranslation()

  const { courseId: cid } = useParams<{ courseId: string }>()
  const path = 'courses/' + encodeURIComponent(cid)
  const [batch, choose] = useState<string[]>([])
  const { data, error, refresh } = useData<Detail>(path, 30000)
  const action = useAction()
  if (!data) return <Loading error={error} />
  return (
    <article>
      <header>
        <Link href={'/courses/' + encodeURIComponent(cid)}>{t('← Back to course')}</Link>
        <h1>{data.name}</h1>
        {data.lectures.length > 0 && (
          <progress
            aria-label={t('Lectures read')}
            max={data.lectures.length}
            value={data.lectures.filter(l => l.finished).length}
          />
        )}
        <p>
          {data.lectures.filter(r => r.finished).length} {t('of')} {data.lectures.length}{' '}
          {t('lectures read')}
        </p>
      </header>
      {!!data.lectures.length && (
        <details open>
          <summary>
            {t('Lectures and notes')} · {data.lectures.length}
          </summary>
          {data.lectures.map(r => (
            <Link key={r.id} className="line" href={'/lectures/' + r.id}>
              {r.finished ? (
                <Check size={17} />
              ) : r.position ? (
                <CircleDot size={16} />
              ) : (
                <Circle size={16} />
              )}
              <span>{displayTitle(r.title)}</span>
              <small>
                {r.state === 'changed'
                  ? 'Updated'
                  : r.finished
                    ? 'Read'
                    : r.position
                      ? 'Continue'
                      : r.ready
                        ? 'Notes ready'
                        : r.state === 'unprepared'
                          ? 'Original'
                          : r.state}
              </small>
            </Link>
          ))}
        </details>
      )}
      {!data.lectures.length && (
        <p>
          {t('No slides here yet.')} <Link href="/settings/classroom">{t('Check sync')}</Link>
        </p>
      )}
      <section>
        {data.lectures.some(r => r.state === 'unprepared') && (
          <details>
            <summary>{t('Prepare earlier lectures')}</summary>
            <p>
              {t(
                'Only selected files will be sent to your teaching model. Each attempt counts toward the daily limit.'
              )}
            </p>
            {data.lectures
              .filter(r => r.state === 'unprepared')
              .map(r => (
                <label className="line" key={r.id}>
                  <input
                    type="checkbox"
                    checked={batch.includes(r.id)}
                    onChange={e =>
                      choose(e.target.checked ? [...batch, r.id] : batch.filter(k => k !== r.id))
                    }
                  />
                  {displayTitle(r.title)}
                </label>
              ))}
            <button
              className="primary"
              disabled={!batch.length || action.busy}
              onClick={() =>
                action.run(async () => {
                  await request(path + '/prepare', { ids: batch })
                  choose([])
                  await refresh()
                }, 'Added to the queue.')
              }
            >
              {t('Queue')} {batch.length} {t('lectures')}
            </button>{' '}
            {action.feedback}
          </details>
        )}
        {data.links.length > 0 && <details>
          <summary>{t('Classroom links')}</summary>
          {data.links.map((l, i) => (
            <a className="line" href={l.url} target="_blank" rel="noreferrer" key={i}>
              {l.title} ↗
            </a>
          ))}
        </details>}
        <details>
          <summary>{t('Learning history')}</summary>
          <MarkdownRenderer
            content={
              data.memory || 'Your history begins when you finish a lecture or try a self-check.'
            }
            allowHtml={false}
            enableImages={false}
          />
        </details>
        <details>
          <summary>{t('How to teach this subject')}</summary>
          <form
            onSubmit={e => {
              e.preventDefault()
              const body = new FormData(e.currentTarget).get('instructions')
              void action.run(async () => {
                await request(path + '/teaching', { body, revision: data.teachingRevision }, 'PUT')
                await refresh()
              }, 'Teaching preferences saved.')
            }}
          >
            <textarea
              name="instructions"
              aria-label={t('Subject teaching instructions')}
              defaultValue={data.teaching}
              placeholder={t('For example, show each step with a dry run in C++.')}
            />
            <button className="primary" disabled={action.busy}>
              {t('Save instructions')}
            </button>{' '}
            {action.feedback}
          </form>
        </details>
      </section>
    </article>
  )
}
