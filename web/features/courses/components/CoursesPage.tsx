'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { GraduationCap, Loader2, Settings2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { apiFetch, apiUrl } from '@/lib/api'
import { CourseStatusBadge, type CourseStatus } from './CourseStatusBadge'

interface CourseCard {
  id: string
  name: string
  section: string
  status: CourseStatus
  counts: Record<string, number>
}

const COUNT_LABELS: [string, string][] = [
  ['Lab Manuals', '{{count}} lab manuals'],
  ['Lab Resources', '{{count}} lab resources'],
  ['Lecture Slides', '{{count}} slides'],
  ['Quizzes & Assignments', '{{count}} quizzes & assignments'],
  ['Books', '{{count}} books'],
  ['Scheme of Studies', '{{count}} outline files'],
  ['Extras', '{{count}} extras'],
]

export default function CoursesPage() {
  const { t } = useTranslation()
  const [courses, setCourses] = useState<CourseCard[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    apiFetch(apiUrl('/api/classroom/my-courses'))
      .then(async res => {
        const data = await res.json()
        if (!res.ok) throw new Error(data.detail)
        setCourses(data.courses)
      })
      .catch(err => setError((err as Error).message))
  }, [])

  return (
    <div className="mx-auto w-full max-w-5xl px-6 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[var(--foreground)]">{t('Courses')}</h1>
          <p className="mt-1 text-sm text-[var(--muted-foreground)]">
            {t("This semester's courses from Google Classroom. Open one to study it.")}
          </p>
        </div>
        {process.env.NEXT_PUBLIC_AUTH_ENABLED === 'false' && (
          <div className="flex gap-4 text-sm">
            <Link className="hover:underline" href="/calendar/exams">{t('Exam planning')}</Link>
            <Link className="hover:underline" href="/courses/preferences">{t('Study settings')}</Link>
          </div>
        )}
        <Link
          href="/settings/classroom"
          className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] px-3 py-2 text-sm hover:bg-[var(--muted)]"
        >
          <Settings2 className="h-4 w-4" />
          {t('Choose courses')}
        </Link>
      </header>

      {error && <p className="text-sm text-[var(--destructive)]">{error}</p>}
      {!courses && !error && (
        <div className="flex justify-center py-16">
          <Loader2 className="h-6 w-6 animate-spin text-[var(--muted-foreground)]" />
        </div>
      )}
      {courses?.length === 0 && (
        <div className="rounded-lg border border-dashed border-[var(--border)] px-6 py-14 text-center">
          <GraduationCap className="mx-auto h-8 w-8 text-[var(--muted-foreground)]" />
          <p className="mt-3 text-sm text-[var(--muted-foreground)]">
            {t('No courses yet. Pick the courses you are taking this semester.')}
          </p>
          <Link
            href="/settings/classroom"
            className="mt-4 inline-flex rounded-md bg-[var(--primary)] px-4 py-2 text-sm text-[var(--primary-foreground)]"
          >
            {t('Choose courses')}
          </Link>
        </div>
      )}
      {courses && courses.length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {courses.map(course => {
            const counts = COUNT_LABELS.filter(([key]) => course.counts[key]).map(([key, label]) =>
              t(label, { count: course.counts[key] })
            )
            return (
              <Link
                key={course.id}
                href={`/courses/${encodeURIComponent(course.id)}`}
                className="group flex flex-col rounded-lg border border-[var(--border)] p-4 transition-colors hover:border-[var(--primary)] hover:bg-[var(--muted)]"
              >
                <div className="flex items-start justify-between gap-3">
                  <GraduationCap className="mt-0.5 h-5 w-5 shrink-0 text-[var(--primary)]" />
                  <CourseStatusBadge status={course.status} />
                </div>
                <h2 className="mt-3 text-[15px] font-medium text-[var(--foreground)]">
                  {course.name}
                </h2>
                {course.section && (
                  <p className="text-xs text-[var(--muted-foreground)]">{course.section}</p>
                )}
                <p className="mt-3 text-xs text-[var(--muted-foreground)]">
                  {counts.length ? counts.join(' · ') : t('No materials downloaded yet')}
                </p>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}
