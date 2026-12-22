'use client'
import { apiFetch, apiUrl } from '@/lib/api'
import { useEffect, useState, useCallback, useRef } from 'react'
export type Lecture = {
  id: string
  course: string
  title: string
  path: string
  ready: boolean
  finished: number
  position: number
  minutes: number
  state: string
  error: string
  concepts: string[]
  due: number
}
export type Subject = {
  knowledge_base?: string
  id: string
  name: string
  section: string
  lectures: Lecture[]
}
export type Academic = {
  id: string
  course: string
  day: string
  through?: string | null
  clock: string
  title: string
  kind: string
  location: string
  tentative: boolean
  source: string
  coverage: string
  editable?: boolean
}
export type Session = {
  lecture: string
  title: string
  stamp: number
  read: boolean
  topics: string[]
  correct: number
  attempts: number
  questions: number
  hints: number
  revisit: { concept: string; reason: string; misconception: string }[]
  next_step: string
}
export type Dashboard = {
  recent: (Session & { course: string })[]
  courses: Subject[]
  events: Academic[]
  minutes: number
  exams: {
    title: string
    course: string
    day: string
    tentative: boolean
    coverage: string
    total: number
    read: number
    missing: number[]
    unknown: number
    blocked: number
    weak: number
    minutes: number
    gap: number
  }[]
  schedule: {
    day: string
    tasks: {
      id: string
      title: string
      course: string
      minutes: number
      review: boolean
      why: string
    }[]
  }[]
  plan: {
    title: string
    course: string
    id: string
    minutes: number
    why: string
    partial: boolean
    review: boolean
  }[]
}
export async function request<T>(
  path: string,
  body?: unknown,
  method = body === undefined ? 'GET' : 'POST'
): Promise<T> {
  const form = body instanceof FormData
  const res = await apiFetch(
    apiUrl('/api/' + (path.startsWith('classroom/') ? '' : 'study/') + path),
    {
      method,
      headers: form ? {} : { 'Content-Type': 'application/json' },
      body: form ? body : JSON.stringify(body),
    }
  )
  const data = await res.json().catch(() => null)
  if (!res.ok || !data)
    throw new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : 'Could not load this information. Please try again.'
    )
  return data
}
export function useData<T>(path: string, interval = 0) {
  const [data, set] = useState<T>(),
    [error, fail] = useState('')
  const version = useRef<symbol | null>(null)
  const refresh = useCallback(async () => {
    const ticket = Symbol()
    version.current = ticket
    try {
      const result = await request<T>(path)
      if (ticket === version.current) {
        set(result)
        fail('')
      }
    } catch (e) {
      if (ticket === version.current) fail((e as Error).message)
    }
  }, [path])
  useEffect(() => {
    const initial = window.setTimeout(refresh, 0)
    const timer = interval
      ? window.setInterval(() => {
          if (!document.hidden) void refresh()
        }, interval)
      : undefined
    return () => {
      version.current = null
      window.clearTimeout(initial)
      window.clearInterval(timer)
    }
  }, [refresh, interval])
  return { data, error, refresh }
}
export function useAction() {
  const [busy, set] = useState(false),
    [message, say] = useState('')
  const run = async (work: () => Promise<void>, success = '') => {
    if (busy) return
    set(true)
    say('')
    try {
      await work()
      say(success)
    } catch (e) {
      say((e as Error).message)
    } finally {
      set(false)
    }
  }
  return { busy, run, feedback: <span role="status">{busy ? 'Working…' : message}</span> }
}
export function Loading({ error }: { error: string }) {
  return <p role="status">{error || 'Opening your study materials…'}</p>
}
export const fileUrl = (course: string, path: string) =>
  apiUrl(
    '/api/classroom/my-courses/' +
      encodeURIComponent(course) +
      '/files/' +
      path.split('/').map(encodeURIComponent).join('/')
  )
export function displayTitle(title: string) {
  return title.replace(/_+/g, ' ').replace(/\s+/g, ' ').trim()
}
export function eventLabel(event: Academic, courses: Subject[] = []) {
  const subject = courses.find(c => c.id === event.course)?.name
  return [subject || (event.course ? 'Course unavailable' : ''), displayTitle(event.title)]
    .filter(Boolean)
    .join(' · ')
}
export function DateRow({ event, courses }: { event: Academic; courses?: Subject[] }) {
  return (
    <div className="line">
      <time>
        {new Date(event.day + 'T12:00').toLocaleDateString('en-GB', {
          day: 'numeric',
          month: 'short',
        })}
      </time>
      <span>
        {eventLabel(event, courses)}
        {event.tentative ? ' · Tentative' : ''}
      </span>
      <small>
        {event.clock} {event.location}
      </small>
    </div>
  )
}
