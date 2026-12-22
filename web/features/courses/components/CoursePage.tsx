'use client'

import Link from 'next/link'
import { scopedUrl } from '@/lib/workspace-scope'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowUp,
  BookOpen,
  ClipboardCheck,
  FileQuestion,
  FlaskConical,
  FileText,
  FolderOpen,
  Loader2,
  Network,
  Presentation,
  ScrollText,
  type LucideIcon,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { apiFetch, apiUrl } from '@/lib/api'
import { setPendingKnowledgeBases, setPendingPrompt } from '@/lib/pending-prompt'
import { MapBody } from '@/features/study/KnowledgeMap'
import { CourseStatusBadge, type CourseStatus } from './CourseStatusBadge'

interface CourseFile {
  name: string
  path: string
  size: number
}

interface CourseDetail {
  id: string
  name: string
  section: string
  knowledge_base: string
  partial_access?: boolean
  status: CourseStatus
  groups: { category: string; files: CourseFile[] }[]
}

const FOLDER_ICONS: Record<string, LucideIcon> = {
  'Lab Manuals': FlaskConical,
  'Lab Resources': FolderOpen,
  'Lecture Slides': Presentation,
  'Quizzes & Assignments': ClipboardCheck,
  Books: BookOpen,
  'Scheme of Studies': ScrollText,
  Extras: FolderOpen,
  Unsorted: FileQuestion,
}

const STARTERS = [
  'Summarize the latest lecture for me.',
  'Quiz me on this course.',
  'What does the course outline cover, and how is it graded?',
  'Explain the hardest topic in the slides so far.',
]

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

export default function CoursePage({ courseId }: { courseId: string }) {
  const { t } = useTranslation()
  const router = useRouter()
  const [course, setCourse] = useState<CourseDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [question, setQuestion] = useState('')

  useEffect(() => {
    apiFetch(apiUrl(`/api/classroom/my-courses/${encodeURIComponent(courseId)}`))
      .then(async res => {
        const data = await res.json()
        if (!res.ok) throw new Error(data.detail)
        setCourse(data)
      })
      .catch(err => setError((err as Error).message))
  }, [courseId])

  const study = (text: string) => {
    if (!course || !text.trim()) return
    // Opens the chat with this course's knowledge base attached, so every
    // answer comes from the course's own materials.
    setPendingKnowledgeBases(course.status === 'ready' ? [course.knowledge_base] : [])
    setPendingPrompt(`${text.trim()}\n\n(${t('Course')}: ${course.name})`)
    router.push(scopedUrl('/chat'))
  }

  if (error) {
    return (
      <div className="mx-auto max-w-4xl px-6 py-8">
        <Link href="/courses" className="text-sm text-[var(--muted-foreground)] hover:underline">
          ← {t('Courses')}
        </Link>
        <p className="mt-6 text-sm text-[var(--destructive)]">{error}</p>
      </div>
    )
  }
  if (!course) {
    return (
      <div className="flex justify-center py-16">
        <Loader2 className="h-6 w-6 animate-spin text-[var(--muted-foreground)]" />
      </div>
    )
  }

  const fileUrl = (file: CourseFile) =>
    apiUrl(
      `/api/classroom/my-courses/${encodeURIComponent(course.id)}/files/${file.path
        .split('/')
        .map(encodeURIComponent)
        .join('/')}`
    )

  return (
    <div className="mx-auto w-full max-w-4xl px-6 py-8">
      <Link
        href="/courses"
        className="inline-flex items-center gap-1 text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
      >
        <ArrowLeft className="h-4 w-4" />
        {t('Courses')}
      </Link>

      <header className="mt-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--foreground)]">{course.name}</h1>
          {course.section && (
            <p className="mt-1 text-sm text-[var(--muted-foreground)]">{course.section}</p>
          )}
        </div>
        <CourseStatusBadge status={course.status} />
      </header>

      <section className="mt-5">
        {course.status !== 'ready' && (
          <p className="mb-3 text-xs text-[var(--muted-foreground)]">
            {t('Course search is unavailable. Chat will open without course materials.')}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-4">
          <button
            type="button"
            disabled={course.status !== 'ready'}
            className="rounded-lg bg-[var(--primary)] px-4 py-2 text-sm font-medium text-[var(--primary-foreground)] disabled:opacity-50"
            onClick={() =>
              study(
                t(
                  'Ask me which lecture or topic I want to start with. Find it in the attached course materials, then teach me one concept at a time. Start with a real-world problem, explain how the solution works and why it leads to the next problem. Use simple language, practical examples and source references. Continue from my follow-up questions.'
                )
              )
            }
          >
            {t('Start learning')}
          </button>
          <Link
            className="text-sm underline"
            href={'/courses/' + encodeURIComponent(course.id) + '/notes'}
          >
            {t('Saved notes and practice')}
          </Link>
          <a href="#materials" className="text-sm underline">
            {course.groups.some(group => group.category === 'Lab Manuals')
              ? t('Lab manuals')
              : t('Materials')}
          </a>
        </div>
        <form
          className="mt-3 flex items-end gap-2"
          onSubmit={event => {
            event.preventDefault()
            study(question)
          }}
        >
          <textarea
            value={question}
            onChange={event => setQuestion(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                study(question)
              }
            }}
            rows={1}
            placeholder={t('Ask anything about {{course}}…', { course: course.name })}
            className="min-h-[44px] min-w-0 flex-1 resize-none rounded-md border border-[var(--border)] bg-transparent px-3 py-2 text-sm outline-none focus:border-[var(--primary)]"
          />
          <button
            type="submit"
            disabled={!question.trim()}
            aria-label={t('Ask')}
            className="flex h-10 w-10 items-center justify-center rounded-md bg-[var(--primary)] text-[var(--primary-foreground)] disabled:opacity-40"
          >
            <ArrowUp className="h-4 w-4" />
          </button>
        </form>
        <details className="mt-2 text-xs text-[var(--muted-foreground)]">
          <summary className="cursor-pointer">{t('Suggested questions')}</summary>
          <div className="mt-2 flex flex-wrap gap-2">
            {STARTERS.map(starter => (
              <button
                key={starter}
                type="button"
                onClick={() => study(t(starter))}
                className="rounded-full border border-[var(--border)] px-3 py-1 text-xs text-[var(--muted-foreground)] hover:border-[var(--primary)] hover:text-[var(--foreground)]"
              >
                {t(starter)}
              </button>
            ))}
          </div>
        </details>
      </section>

      {process.env.NEXT_PUBLIC_AUTH_ENABLED === 'false' && (
        <details open className="course-knowledge mt-6">
          <summary className="cursor-pointer text-sm font-medium">
            <Network aria-hidden className="mx-1 inline h-4 w-4 text-[var(--primary)]" />
            {t('Knowledge map')}
          </summary>
          <MapBody course={course} />
        </details>
      )}

      <section id="materials" className="mt-8 scroll-mt-4">
        <h2 className="text-sm font-medium text-[var(--foreground)]">{t('Materials')}</h2>
        {course.partial_access && (
          <p role="status" className="mt-2 text-sm text-[var(--muted-foreground)]">
            {t('Google limited access during the last sync. Some posts may be missing.')}{' '}
            <a className="underline" target="_blank" rel="noreferrer"
              href={'https://classroom.google.com/c/' + btoa(course.id).replace(/=+$/, '')}>
              {t('Open Google Classroom')}
            </a>
          </p>
        )}
        {course.groups.length === 0 ? (
          <p className="mt-2 text-sm text-[var(--muted-foreground)]">
            {t('Nothing downloaded yet. Run Sync now in Settings > Google Classroom.')}
          </p>
        ) : (
          <div className="mt-3 space-y-5">
            {course.groups.map(group => {
              const Icon = FOLDER_ICONS[group.category] ?? FolderOpen
              return (
                <div key={group.category}>
                  <h3 className="flex items-center gap-2 text-[13px] font-medium text-[var(--foreground)]">
                    <Icon className="h-4 w-4 text-[var(--muted-foreground)]" />
                    {t(group.category)}
                    <span className="text-xs font-normal text-[var(--muted-foreground)]">
                      {group.files.length}
                    </span>
                  </h3>
                  <ul className="mt-2 divide-y divide-[var(--border)] rounded-md border border-[var(--border)]">
                    {group.files.map(file => (
                      <li key={file.path}>
                        <a
                          href={fileUrl(file)}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center justify-between gap-3 px-3 py-2 text-sm hover:bg-[var(--muted)]"
                        >
                          <span className="flex min-w-0 items-center gap-2">
                            <FileText className="h-4 w-4 shrink-0 text-[var(--muted-foreground)]" />
                            <span className="truncate">{file.name}</span>
                          </span>
                          <span className="shrink-0 text-xs text-[var(--muted-foreground)]">
                            {formatSize(file.size)}
                          </span>
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
