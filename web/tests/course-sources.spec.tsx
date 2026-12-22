import { expect, it } from 'vitest'
import { courseSources } from '@/components/chat/CourseSources'
import { compactTracePreview } from '@/features/chat/trace/memory'
import type { StreamEvent } from '@/features/chat/model/protocol'

it('keeps verified page positions and builds local links on replay', () => {
  const book = { type: 'rag', kb_name: 'PDC Section', document_key: 'Book.pdf', page_index: 118 }
  const event: StreamEvent = {
    type: 'sources',
    source: 'chat',
    stage: '',
    content: '',
    timestamp: 1,
    metadata: {
      sources: [
        book,
        book,
        { ...book, page_index: 0 },
        { ...book, document_key: '../unsafe.pdf' },
        {
          type: 'rag',
          kb_name: 'PDC Section',
          title: 'Week 1.pptx',
          content: '--- Slide 7 ---\nExample\n--- Slide 8 ---',
        },
      ],
    },
  }
  const docs = courseSources(compactTracePreview([event]).events)
  expect(docs).toHaveLength(2)
  expect([...docs[0].pages.keys()]).toEqual([7, 8])
  expect(new URL(docs[0].url, 'http://localhost').searchParams.get('source')).toBe(
    '/api/knowledge-bases/PDC%20Section/files/Week%201.pptx'
  )
  expect([...docs[1].pages.keys()]).toEqual([119, 1])
})
