import '@/features/study/study.css'

export default function LearningToolsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="study">
      <div id="study-content">{children}</div>
    </div>
  )
}
