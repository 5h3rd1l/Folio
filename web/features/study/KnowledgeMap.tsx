'use client'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { startStudyPrompt } from '@/lib/pending-prompt'
import { displayTitle, Loading, request, useAction, useData, type Subject } from './api'

import { scopedUrl } from '@/lib/workspace-scope'
import './knowledge-map.css'

type MapCourse = Pick<Subject, 'id' | 'name' | 'knowledge_base'>

export function StartLesson({
  course,
  title,
  topic,
  review,
}: {
  course: MapCourse
  title?: string
  topic?: string
  review?: boolean
}) {
  const { t } = useTranslation()
  const router = useRouter()
  return (
    <button
      className="primary"
      onClick={() => {
        const prompt = title
          ? (topic
              ? 'Teach me ' + topic + ' from '
              : review
                ? 'Review the gaps in '
                : 'Continue where I left off, or start from the basics in ') +
            title +
            '.'
          : 'Ask which lecture or topic I want to study.'
        startStudyPrompt(prompt + '\nCourse: ' + course.name, course.knowledge_base || '')
        router.push(scopedUrl('/chat'))
      }}
    >
      {topic ? t('Teach me this concept') : t('Start studying')} <ArrowRight size={16} />
    </button>
  )
}

type Lesson = {
  id: string
  title: string
  topics: string[]
  exams: string[]
  links: {
    topic: string
    other: string
    relation: string
    tentative: number
    lecture?: string
    course?: string
    practice?: string
    edge_id?: number
  }[]
  progress: Record<string, { state: string; edge_id: number; reason: string; attempts: number }>
}

function LectureGraph({
  lesson,
  topic,
  zoom,
  choose,
}: {
  lesson: Lesson
  topic: string
  zoom: number
  choose: (name: string) => void
}) {
  const { t } = useTranslation()
  const topics = lesson.topics
  const height = Math.max(120, topics.length * 52)
  const y = (i: number) => height / 2 + (i - (topics.length - 1) / 2) * 52
  return (
    <div className="lecture-graph" role="group" aria-label={t('Lecture and concepts')}>
      <div
        style={{ position: 'relative', width: '100%', minWidth: 500 * zoom, height: height * zoom }}
      >
        <svg
          aria-hidden="true"
          width="100%"
          height="100%"
          viewBox={'0 0 500 ' + height}
          preserveAspectRatio="none"
        >
          {topics.map((name, i) => (
            <path
              key={name}
              d={'M 156 ' + height / 2 + ' C 214 ' + height / 2 + ' 188 ' + y(i) + ' 251 ' + y(i)}
              stroke={name === topic ? 'var(--leaf)' : 'var(--rule)'}
              strokeWidth={name === topic ? 2.5 : 1.5}
              fill="none"
            />
          ))}
          {lesson.links
            .filter(
              l =>
                !l.lecture &&
                (l.topic === topic || l.other === topic) &&
                topics.includes(l.topic) &&
                topics.includes(l.other)
            )
            .map((l, i) => {
              const a = y(topics.indexOf(l.topic)),
                b = y(topics.indexOf(l.other))
              return (
                <path
                  key={i}
                  d={'M 443 ' + a + ' C 499 ' + a + ' 499 ' + b + ' 443 ' + b}
                  stroke="var(--leaf)"
                  strokeWidth={1.5}
                  strokeDasharray={l.tentative ? '4 3' : undefined}
                  fill="none"
                />
              )
            })}
        </svg>
        <Link title={displayTitle(lesson.title)} href={'/lectures/' + lesson.id} style={{ fontSize: 13 * zoom }}>
          {displayTitle(lesson.title)}
        </Link>
        {topics.map((name, i) => (
          <button
            key={name}
            type="button"
            title={name}
            data-state={lesson.progress[name]?.state}
            aria-pressed={name === topic}
            onClick={() => choose(name)}
            style={{ top: y(i) * zoom, fontSize: 13 * zoom, height: 40 * zoom }}
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  )
}

export function MapBody({ course }: { course: MapCourse }) {
  const { t } = useTranslation()
  const { data, error, refresh } = useData<{ lectures: Lesson[] }>(
    'courses/' + encodeURIComponent(course.id) + '/map'
  )
  const [query, search] = useState('')
  const [selection, select] = useState('')
  const [zoom, scale] = useState(1)
  const [undo, setUndo] = useState<number>()
  const action = useAction()
  if (!data) return <Loading error={error} />
  const nodes = data.lectures.flatMap(lesson =>
    lesson.topics.map(topic => ({ lesson, topic, key: lesson.id + ':' + topic }))
  )
  if (!nodes.length && !undo)
    return <p>{t('Prepare lecture notes to see the concepts in this course.')}</p>
  const visible = nodes.filter(n =>
    (n.topic + ' ' + n.lesson.title).toLowerCase().includes(query.toLowerCase())
  )
  const current = visible.find(n => n.key === selection) ?? visible[0]
  const { lesson, topic } = current ?? {}
  const progress = lesson?.progress[topic]
  const related =
    lesson?.links.filter(l => l.topic === topic || (!l.lecture && l.other === topic)) ?? []
  return (
    <div className="concept-map">
      {undo && (
        <button
          disabled={action.busy}
          onClick={() =>
            void action.run(async () => {
              await request('graph/undo/' + undo, {})
              setUndo(undefined)
              await refresh()
            })
          }
        >
          {t('Undo dismissal')}
        </button>
      )}
      {action.feedback}
      <input
        aria-label={t('Find concept or lecture')}
        placeholder={t('Find a concept or lecture')}
        value={query}
        onChange={e => search(e.target.value)}
      />
      {!current ? (
        <p>{t('No matching concepts')}</p>
      ) : (
        <>
          <select
            aria-label={t('Concept')}
            value={current.key}
            onChange={e => select(e.target.value)}
          >
            {visible.map(n => (
              <option key={n.key} value={n.key}>
                {n.topic} · {displayTitle(n.lesson.title)}
              </option>
            ))}
          </select>
          <label>
            {t('Zoom')}{' '}
            <input
              type="range"
              min=".8"
              max="1.5"
              step=".1"
              value={zoom}
              onChange={e => scale(+e.target.value)}
            />
          </label>
          <LectureGraph
            lesson={lesson}
            topic={topic}
            zoom={zoom}
            choose={name => {
              search('')
              select(lesson.id + ':' + name)
            }}
          />
          <div>
            <Link href={'/lectures/' + lesson.id}>{displayTitle(lesson.title)}</Link>
            {lesson.exams.map(exam => (
              <small key={exam}> · {exam} coverage</small>
            ))}
            <div className="map-node" data-state={progress?.state}>
              <strong>{topic}</strong> · {progress?.state ?? 'No recorded practice'}
            </div>
            {progress && (
              <small>{t('{{count}} recorded attempts', { count: progress.attempts })}</small>
            )}
            {progress?.reason && <p>{progress.reason}</p>}
            {related.map((l, i) => {
              const reverse = l.topic !== topic
              const target = reverse ? l.topic : l.other
              return (
                <div className="map-branch" key={i}>
                  <small>
                    {reverse && l.relation === 'REQUIRES'
                      ? 'Needed for'
                      : l.relation.toLowerCase().replaceAll('_', ' ')}
                    {l.tentative ? ' · possible' : ''} →{' '}
                  </small>
                  {l.lecture ? (
                    <Link href={'/lectures/' + l.lecture}>
                      {l.course} · {displayTitle(target)} {l.practice}
                    </Link>
                  ) : (
                    <button
                      onClick={() => {
                        search('')
                        select(lesson.id + ':' + target)
                      }}
                    >
                      {target}
                    </button>
                  )}
                  {l.edge_id && (
                    <button
                      disabled={action.busy}
                      onClick={() =>
                        void action.run(async () => {
                          await request('graph/correct', { edge_id: l.edge_id })
                          setUndo(l.edge_id)
                          await refresh()
                        })
                      }
                    >
                      {t('Dismiss link')}
                    </button>
                  )}
                </div>
              )
            })}
          </div>
          <div className="actions">
            <StartLesson course={course} title={lesson.title} topic={topic} />
            {progress && (
              <button
                disabled={action.busy}
                onClick={() =>
                  void action.run(async () => {
                    await request('graph/correct', { edge_id: progress.edge_id })
                    setUndo(progress.edge_id)
                    await refresh()
                  }, 'Observation dismissed. Original attempt retained.')
                }
              >
                {t('Dismiss observation')}
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}
