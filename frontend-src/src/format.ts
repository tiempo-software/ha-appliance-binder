// Bytes as people read them: "412 KB", "3.2 MB", "1.1 GB". Decimal units,
// the same as Home Assistant's data size sensors.
export function formatBytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} KB`;
}
