export type PluginStatus = {
  state: string
  message: string
}

export type NativePerformanceState = {
  installed: boolean
  enabled: boolean
  active: boolean
  available: boolean
  needsSetup: boolean
  blockedReason: string | null
  conflictingPlugins?: string[]
}

export type NativePerformanceResult = {
  ok: boolean
  state: NativePerformanceState | null
  error?: string
}

export type CpuBoostState = {
  available: boolean
  enabled: boolean | null
  savedEnabled: boolean | null
  blockedReason: string
  conflictingPlugins: string[]
}

export type CpuBoostResult = {
  ok: boolean
  state: CpuBoostState
  error?: string
}

export type ControllerMode = 'gamepad' | 'desktop'
export type TrackpadMode = 'default' | 'disabled' | 'directional_buttons' | 'mouse_drag_fix'
export type UpdateChannel = 'stable' | 'prerelease'

export type ReleaseTarget = {
  id: number
  tagName: string
  version: string
  prerelease: boolean
  assetId: number
}

export type PluginUpdateStatus = {
  revision: number
  phase: 'idle' | 'checking' | 'downloading' | 'staging' | 'ready' | 'restarting' | 'error'
  channel: UpdateChannel | null
  release: ReleaseTarget | null
  downloadedBytes: number
  totalBytes: number | null
  error: string | null
}

export type GyroMountMatrixFixState = {
  visible: boolean
  enabled: boolean
  available: boolean
  builtIn: boolean
  blockedReason: string | null
  systemPath: string
  managedPath: string
  managedOverrideExists: boolean
  managedOverrideOwned: boolean
  managedOverrideHasMatrix: boolean
}

export type CleanupStepResult = {
  name: string
  ok: boolean
  changed: boolean
  message: string
}

export type PerGameRemapTarget =
  | 'none'
  | 'a'
  | 'b'
  | 'x'
  | 'y'
  | 'select'
  | 'start'
  | 'lb'
  | 'rb'
  | 'lt'
  | 'rt'
  | 'ls'
  | 'rs'
  | 'dpad_up'
  | 'dpad_down'
  | 'dpad_left'
  | 'dpad_right'

export type DebugInfoSnapshot = {
  deviceIdentity: {
    vendorName: string | null
    productName: string | null
    boardName: string | null
    boardVendor: string | null
  }
  osContext: {
    prettyName: string | null
    kernelRelease: string | null
  }
  firmware: {
    ecVersion: string | null
    displayVersion: string | null
  }
  memory: {
    systemRamGb: number | null
    activeVramGb: number | null
  }
  inputPlumber: {
    available: boolean
    version: string | null
    profileName: string | null
    profilePath: string | null
    controllerMode: ControllerMode | null
    controllerModeAvailable: boolean
    targetGamepadPresent: boolean
    targetGamepadPath: string | null
    keyboardPresent: boolean
    keyboardPath: string | null
    controllerRuntimeState: string
    gyroMountMatrixFix: GyroMountMatrixFixState
  }
  zotacZoneKernelDrivers: {
    zotacZoneHidLoaded: boolean
  }
  gamescope: {
    version: string | null
    builtInAvailable: boolean
    managedProfileInstalled: boolean
    greenTintFixEnabled: boolean
    verificationState: string
    baseAssetAvailable: boolean
    greenTintAssetAvailable: boolean
  }
  deckyZoneStatus: {
    message: string
  }
}

export type SystemReport = {
  generatedAt: string
  summary: {
    pluginVersion: string
    deckyVersion: string
    os: string
    kernel: string
    vram: string
    battery: string
  }
  text: string
  truncated: boolean
  logIncluded: boolean
}

export type LeftTrackpadBehavior = Exclude<TrackpadMode, 'mouse_drag_fix'>

export type ControllerMappingProfile = {
  buttons: { home: 'screenshot' | 'steam_home' }
  dials: Record<'left' | 'right', 'volume' | 'brightness' | 'custom'>
  bindings: Record<string, string | null>
  behaviors: { left: LeftTrackpadBehavior; right: TrackpadMode }
}

export type PerGameSettings = {
  controllerMapping?: Omit<ControllerMappingProfile, 'buttons'> & { buttons?: ControllerMappingProfile['buttons'] } | null
  enabled: boolean
  buttonPromptFixEnabled: boolean
  trackpadMode: TrackpadMode
  rumbleEnabled: boolean
  rumbleIntensity: number
  m1RemapTarget: PerGameRemapTarget
  m2RemapTarget: PerGameRemapTarget
}

export type ActiveGame = {
  appid: string
  display_name: string
  icon_data?: string
  icon_data_format?: string
  icon_hash?: string
  local_cache_version?: number | string
}

export type VramState = {
  available: boolean
  pendingVramGb: number | null
  activeVramGb: number | null
  rebootRequired: boolean
  minVramGb: number
  maxVramGb: number
}

export type PluginSettings = {
  updateChannel: UpdateChannel
  legacyLayoutEnabled: boolean
  controllerMode: ControllerMode | null
  controllerModeAvailable: boolean
  homeButtonEnabled: boolean
  brightnessDialFixEnabled: boolean
  gyroMountMatrixFix: GyroMountMatrixFixState
  trackpadMode: TrackpadMode
  zotacGlyphsEnabled: boolean
  zotacLaunchAnimationsEnabled: boolean
  zotacDeviceArtworkEnabled: boolean
  hideUnsupportedButtonsEnabled: boolean
  remainingBatteryTimeFixEnabled: boolean
  remainingBatteryTimeFixAvailable: boolean
  gamescopeZotacProfileBuiltIn: boolean
  gamescopeZotacProfileInstalled: boolean
  gamescopeGreenTintFixEnabled: boolean
  gamescopeDisplayRestartRequired: boolean
  gamescopeZotacProfileTargetPath: string
  gamescopeZotacProfileVerificationState: string
  inputplumberAvailable: boolean
  pluginVersionNum?: string
  rumbleEnabled: boolean
  rumbleIntensity: number
  rumbleAvailable: boolean
  perGameSettings: Record<string, PerGameSettings>
  vram: VramState
}

export type PluginResetResult = {
  ok: boolean
  settings: PluginSettings
  status: PluginStatus
  steps: CleanupStepResult[]
}

export type PluginReapplyResult = {
  ok: boolean
  settings: PluginSettings
  status: PluginStatus
}

export type InputPlumberUpdateStatus = {
  supported: boolean
  available: boolean
  managed: boolean
  activeVersion: string | null
  systemVersion: string | null
  latestVersion: string | null
  updateAvailable: boolean
  canRestore: boolean
  busy: boolean
  message: string | null
  checkedAt: number | null
  checkError: string | null
}

export type InputPlumberUpdateResult = PluginReapplyResult & {
  update: InputPlumberUpdateStatus
}

export type FanPoint = { temperature: number; fanRPMpercent: number }
export type PowerControlFanProfile = { name: string; curve: FanPoint[] }
export type FanMode = 'auto' | 'manual' | 'custom'
export type FanControlState = {
  mode: FanMode
  manualSpeed: number
  curve: FanPoint[]
  defaultCurve: FanPoint[]
  revision: number
  error: string
  available: boolean
  active: boolean
  suspended: boolean
  blockedReason: string
  conflictingPlugins: string[]
  temperature: number | null
  rpm: number | null
  dutyPercent: number | null
  hardwareMode?: number
}
export type FanControlResult = { ok: true; state: FanControlState } | { ok: false; error: string }
