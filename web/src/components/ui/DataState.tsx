interface DataStateProps {
  title: string
  detail: string
  tone?: 'empty' | 'error'
}

export function DataState({ title, detail, tone = 'empty' }: DataStateProps) {
  return (
    <section className={`data-state data-state--${tone}`} aria-live="polite">
      <h2>{title}</h2>
      <p>{detail}</p>
    </section>
  )
}
