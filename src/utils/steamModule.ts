import { findModuleExport, findVar } from '@decky/ui'

// Steam Beta keeps some former exports private. Decky UI 5 can look inside
// those module scopes, while UI 4 on Stable only exposes the export lookup.
export function findSteamValue<T>(predicate: Parameters<typeof findModuleExport>[0]): T | undefined {
  return findModuleExport(predicate) ?? findVar?.(predicate)
}
