export default function Card({ title, actions, children, className = '' }) {
  return (
    <section className={`card ${className}`.trim()}>
      {(title || actions) && (
        <header className="card-header">
          {title && <h2 className="card-title">{title}</h2>}
          {actions && <div className="row-wrap">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}
