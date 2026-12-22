import CoursePage from '@/features/courses/components/CoursePage'

export default async function Course({ params }: { params: Promise<{ courseId: string }> }) {
  const { courseId } = await params
  return (
    <div className="h-full overflow-y-auto">
      <CoursePage key={courseId} courseId={courseId} />
    </div>
  )
}
