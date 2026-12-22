'use client'

import { BookOpen, Presentation } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { knowledgeBaseFilePath } from '@/features/knowledge/api/client'
import { apiUrl } from '@/lib/api'

type DocumentLinks = {
  name: string
  course: string
  slides: boolean
  url: string
  pages: Map<number, string>
}

export function courseSources(events: StreamEvent[]) {
  const docs = new Map<string, DocumentLinks>()
  for (const event of events) {
    if (event.type !== 'sources' || !Array.isArray(event.metadata.sources)) continue
    for (const row of event.metadata.sources) {
      if (row?.type !== 'rag' || row.presentation) continue
      const course = row.kb_name
      const path = row.document_key || row.title
      if (
        typeof course !== 'string' ||
        typeof path !== 'string' ||
        !course ||
        /[/\\]/.test(course) ||
        !/\.(pdf|pptx?)$/i.test(path) ||
        [course, ...path.split('/')].some(s => !s || s === '.' || s === '..' || s.includes('\\'))
      )
        continue
      const raw = knowledgeBaseFilePath(course, path)
      const slides = /\.pptx?$/i.test(path)
      const url = apiUrl(slides ? '/api/file-preview/pdf?source=' + encodeURIComponent(raw) : raw)
      const doc = docs.get(url) ?? {
        name: path.split('/').pop()!,
        course,
        slides,
        url,
        pages: new Map<number, string>(),
      }
      docs.set(url, doc)
      const excerpt = typeof row.content === 'string' ? row.content : ''
      const markers = slides ? [...excerpt.matchAll(/--- Slide (\d+) ---/gi)] : []
      const pages = markers.length
        ? markers.map(match => Number(match[1]))
        : [
            Number.isSafeInteger(row.page_index) && row.page_index >= 0
              ? row.page_index + 1
              : Number(row.page),
          ]
      for (const page of pages) {
        if (Number.isSafeInteger(page) && page > 0)
          doc.pages.set(page, excerpt.replace(/\s+/g, ' ').trim().slice(0, 140))
      }
    }
  }
  return [...docs.values()].sort((a, b) => Number(b.slides) - Number(a.slides))
}

export function CourseSources({ events }: { events: StreamEvent[] }) {
  const { t } = useTranslation()
  const docs = courseSources(events)
  if (!docs.length) return null
  return (
    <div className="mb-4 flex flex-wrap gap-2" aria-label={t('Retrieved sources')}>
      {docs.map(doc => {
        const Icon = doc.slides ? Presentation : BookOpen
        const pages = [...doc.pages.keys()].sort((a, b) => a - b)
        const link = (page?: number) => doc.url + (page ? '#page=' + page : '')
        return (
          <div
            key={doc.url}
            className="inline-flex max-w-full flex-wrap items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--muted)] px-2 py-1 text-xs"
          >
            <a
              href={link(pages[0])}
              target="_blank"
              rel="noopener noreferrer"
              title={doc.course + ' · ' + doc.name}
              className="inline-flex min-w-0 max-w-full items-center gap-2 rounded py-1 font-medium hover:underline"
            >
              <Icon size={15} className="shrink-0 text-[var(--primary)]" />
              <span className="truncate">{doc.name.replace(/_/g, ' ')}</span>
            </a>
            {pages.map(page => {
              const label = doc.slides
                ? t('Slide {{n}}', { n: page })
                : t('PDF p. {{n}}', { n: page })
              return (
                <a
                  key={page}
                  href={link(page)}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={doc.pages.get(page)}
                  aria-label={doc.name + ' · ' + label}
                  className="rounded bg-[var(--background)] px-2 py-1 tabular-nums hover:underline"
                >
                  {label}
                </a>
              )
            })}
          </div>
        )
      })}
    </div>
  )
}
