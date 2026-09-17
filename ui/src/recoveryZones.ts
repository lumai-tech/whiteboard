const RECOVERY_SITE_BY_CONFIGURATION: Readonly<Record<string, string>> = {
  controlled_recovery_azores_synthetic: "synthetic:azores_region_demo_v0",
  controlled_recovery_azores_targeting_synthetic: "synthetic:azores_region_demo_v0",
  controlled_recovery_koonibba_synthetic: "synthetic:koonibba_region_demo_v0",
  controlled_recovery_koonibba_targeting_synthetic: "synthetic:koonibba_region_demo_v0",
};

export function recoverySiteForConfiguration(configuration: string): string | undefined {
  return RECOVERY_SITE_BY_CONFIGURATION[configuration];
}
