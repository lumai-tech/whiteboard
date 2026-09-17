export function ApiLoadingCard({ label }: { label: string }): JSX.Element {
  return (
    <section className="wb-card">
      <p className="wb-caption">Loading {label}...</p>
    </section>
  );
}

export function ApiErrorCard({ message }: { message: string }): JSX.Element {
  return (
    <section className="wb-card wb-card--error">
      <p className="wb-caption">{message}</p>
    </section>
  );
}
