export type UqMode = "Nominal" | "Range" | "Distribution" | "Sensitivity";

type UqModeFilterProps = {
  value: UqMode;
  onChange: (mode: UqMode) => void;
  label?: string;
};

export function UqModeFilter({
  value,
  onChange,
  label = "UQ Filter",
}: UqModeFilterProps): JSX.Element {
  return (
    <div className="wb-filter-row">
      <label className="wb-filter-field">
        <span className="wb-filter-label">{label}</span>
        <select
          aria-label={label}
          className="wb-filter-select"
          value={value}
          onChange={(event) => onChange(event.target.value as UqMode)}
        >
          <option value="Nominal">Nominal</option>
          <option value="Range">Range</option>
          <option value="Distribution">Distribution</option>
          <option value="Sensitivity">Sensitivity</option>
        </select>
      </label>
    </div>
  );
}
