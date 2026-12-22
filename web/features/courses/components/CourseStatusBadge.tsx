'use client'

import { useTranslation } from 'react-i18next'

export type CourseStatus = 'ready' | 'indexing' | 'not_ready' | 'not_synced'

const STYLES: Record<CourseStatus, { label: string; className: string }> = {
  ready: {
    label: 'Ready to study',
    className: 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400',
  },
  indexing: {
    label: 'Preparing materials…',
    className: 'bg-amber-500/10 text-amber-600 dark:text-amber-400',
  },
  not_ready: {
    label: 'Not searchable yet',
    className: 'bg-[var(--muted)] text-[var(--muted-foreground)]',
  },
  not_synced: {
    label: 'Sync to download',
    className: 'bg-[var(--muted)] text-[var(--muted-foreground)]',
  },
}

export function CourseStatusBadge({ status }: { status: CourseStatus }) {
  const { t } = useTranslation()
  const style = STYLES[status] ?? STYLES.not_ready
  return (
    <span
      className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${style.className}`}
    >
      {t(style.label)}
    </span>
  )
}
