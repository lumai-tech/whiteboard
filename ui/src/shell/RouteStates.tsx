type RouteStateProps = {
  title: string;
  message?: string;
};

export function RouteLoadingState({ title }: RouteStateProps): JSX.Element {
  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{title}</p>
      </header>
      <div className="wb-card">
        <p className="wb-caption">Loading route...</p>
      </div>
    </section>
  );
}

export function RouteErrorState({ title, message }: RouteStateProps): JSX.Element {
  return (
    <section className="wb-page">
      <header className="wb-page__header">
        <p className="wb-section-header">{title}</p>
      </header>
      <div className="wb-card wb-card--error">
        <p className="wb-caption">{message ?? "Route failed to load."}</p>
      </div>
    </section>
  );
}
