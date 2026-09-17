function isTruthyFeatureFlag(value: string | undefined, defaultValue: boolean): boolean {
  if (value === undefined) return defaultValue;
  const normalized = value.trim().toLowerCase();
  if (normalized === "0" || normalized === "false" || normalized === "off" || normalized === "no") {
    return false;
  }
  if (normalized === "1" || normalized === "true" || normalized === "on" || normalized === "yes") {
    return true;
  }
  return defaultValue;
}

export function isConopsCockpitEnabled(): boolean {
  return isTruthyFeatureFlag(import.meta.env.VITE_ENABLE_CONOPS_COCKPIT, true);
}
