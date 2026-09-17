export function InspectButton({
  onClick,
  label = "Inspect",
}: {
  onClick: () => void;
  label?: string;
}): JSX.Element {
  return (
    <button type="button" className="wb-inspect-btn" onClick={onClick}>
      {label}
    </button>
  );
}
