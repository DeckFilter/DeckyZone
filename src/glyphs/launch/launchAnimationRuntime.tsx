import { afterPatch, beforePatch, findModule, findVar, IconsModule, type Patch } from "@decky/ui"
import { cloneElement, createElement, isValidElement, useSyncExternalStore, type ComponentType, type ReactNode } from "react"
import { ZotacZone, type ZotacZoneAnimationName, type ZotacZoneProps } from "./ZotacZone"

type LaunchProps = Omit<ZotacZoneProps, "animationName"> & { animationName?: string }
type ElementFactory = (...args: unknown[]) => unknown
type JsxRuntime = { jsx: ElementFactory; jsxs: ElementFactory }
type PatchedFactory = ElementFactory & { __deckyPatch?: Patch }

const RECONCILE_INTERVAL_MS = 3000
let enabled = false
let runtime: { reconcile: () => void; cleanup: () => void } | undefined
let reconcileTimer: ReturnType<typeof setInterval> | null = null
const listeners = new Set<() => void>()

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

function isAnimationName(name: string): name is ZotacZoneAnimationName {
  return name === "None" || name === "ThumbstickMoveAnimation" ||
    name === "MouseMoveTriggerClick" || name === "TouchscreenAnimation"
}

function isPatchAttached(patch: Patch) {
  const visited = new Set<ElementFactory>()
  let current = patch.object[patch.property] as PatchedFactory | undefined
  while (typeof current === "function" && !visited.has(current)) {
    if (current === patch.patchedFunction) return true
    visited.add(current)
    current = current.__deckyPatch?.original as PatchedFactory | undefined
  }
  return false
}

function createLaunchArtwork(NativeArtwork: ComponentType<LaunchProps>) {
  return function LaunchArtwork(props: LaunchProps) {
    // A launch screen may still be mounted when the setting is disabled or
    // the plugin unloads. Restore its native artwork immediately as well.
    const active = useSyncExternalStore(subscribe, () => enabled)
    const { animationName = "None", ...svgProps } = props
    if (!active || !isAnimationName(animationName)) {
      return createElement(NativeArtwork, props)
    }
    return <ZotacZone {...svgProps} animationName={animationName}
      data-deckyzone-launch-animation={animationName} />
  }
}

// In the module-based Steam client the launch overview is a writable forwardRef.
// Replace only its Legion Go illustration. Steam reuses that SVG in other screens.
function installInterstitialPatch() {
  const overview = findVar(value => {
    const source = value?.render?.toString()
    return source?.includes("imgReactNode") && source.includes("#LaunchApp_ControlsConfiguration_ThisGameWillUse")
  })
  const NativeArtwork = IconsModule?.LegionGoS as ComponentType<LaunchProps> | undefined
  if (!NativeArtwork || !overview || !Object.getOwnPropertyDescriptor(overview, "render")?.writable) return
  const LaunchArtwork = createLaunchArtwork(NativeArtwork)
  let patch: Patch | undefined
  const reconcile = () => {
    if (patch && isPatchAttached(patch)) return
    patch = afterPatch(overview, "render", (_args, result: ReactNode) => {
      if (!isValidElement<{ children: ReactNode[] }>(result) || !Array.isArray(result.props.children)) return result
      let replaced = false
      const children = result.props.children.map(container => {
        if (!isValidElement<{ children: ReactNode }>(container) || container.type !== "div") return container
        const artwork = container.props.children
        if (!isValidElement<LaunchProps>(artwork) || artwork.type !== NativeArtwork) return container
        replaced = true
        return cloneElement(container, undefined, createElement(LaunchArtwork, artwork.props))
      })
      return replaced ? cloneElement(result, undefined, ...children) : result
    })
  }
  reconcile()
  runtime = {
    reconcile,
    cleanup() {
      if (patch && isPatchAttached(patch)) patch.unpatch()
    },
  }
}

function installLaunchAnimationPatch() {
  if (typeof findVar === "function") {
    installInterstitialPatch()
    return
  }

  // Resolve semantic exports through Decky's module cache; Steam chunk names
  // and hashed class names change between client builds.
  const icons = findModule((module) => typeof module?.LegionGoS === "function") as
    { LegionGoS: ComponentType<LaunchProps> } | undefined
  const classes = findModule((module) =>
    typeof module?.LegionGoSvg === "string" &&
    typeof module?.ControllerInterstitialAnimationContainer === "string",
  ) as { LegionGoSvg: string } | undefined
  const jsx = findModule((module) =>
    typeof module?.jsx === "function" && typeof module?.jsxs === "function",
  ) as JsxRuntime | undefined
  if (!icons || !classes || !jsx) {
    return
  }

  const NativeArtwork = icons.LegionGoS
  const LaunchArtwork = createLaunchArtwork(NativeArtwork)

  function replaceLaunchArtwork(args: unknown[]) {
    // The same native drawing is used by controller editors. Only replace the
    // element carrying Steam's launch-illustration class, before React mounts it.
    if (!enabled || args[0] !== NativeArtwork) {
      return
    }
    const props = args[1] as LaunchProps | undefined
    if (typeof props?.className === "string" &&
        props.className.split(/\s+/).includes(classes!.LegionGoSvg)) {
      args[0] = LaunchArtwork
    }
  }

  const patches = new Map<keyof JsxRuntime, Patch>()
  const restoreProperties: (() => void)[] = []
  let stopped = false
  let reconciling = false
  let reconcileQueued = false

  function reconcile() {
    if (stopped || !enabled || reconciling) return
    reconciling = true
    try {
      for (const key of ["jsx", "jsxs"] as const) {
        const patch = patches.get(key)
        if (patch && isPatchAttached(patch)) continue
        patches.set(key, beforePatch(jsx, key, replaceLaunchArtwork))
      }
    } finally {
      reconciling = false
    }
  }

  function cleanup() {
    stopped = true
    for (const patch of patches.values()) {
      // Decky's patcher cannot unpatch a function another owner has replaced.
      if (isPatchAttached(patch)) patch.unpatch()
    }
    patches.clear()
    for (const restore of restoreProperties) restore()
  }

  // Decky's React 19 toast renderer temporarily replaces these factories, then
  // restores versions captured before plugins loaded. Wait until its synchronous
  // render finishes before repairing our hooks; never intercept its hook stubs.
  try {
    for (const key of ["jsx", "jsxs"] as const) {
      const descriptor = Object.getOwnPropertyDescriptor(jsx, key)
      if (!descriptor?.configurable || !descriptor.writable || !("value" in descriptor)) continue
      let current = jsx[key]
      const get = () => current
      Object.defineProperty(jsx, key, {
        configurable: true,
        enumerable: descriptor.enumerable,
        get,
        set(value: ElementFactory) {
          current = value
          if (stopped || reconciling || reconcileQueued) return
          reconcileQueued = true
          queueMicrotask(() => {
            reconcileQueued = false
            try {
              reconcile()
            } catch (error) {
              console.warn("DeckyZone: couldn't restore launch artwork", error)
            }
          })
        },
      })
      restoreProperties.push(() => {
        if (Object.getOwnPropertyDescriptor(jsx, key)?.get === get) {
          Object.defineProperty(jsx, key, { ...descriptor, value: current })
        }
      })
    }
    reconcile()
    runtime = { reconcile, cleanup }
  } catch (error) {
    cleanup()
    console.warn("DeckyZone: couldn't attach launch artwork", error)
  }
}

export function syncLaunchAnimationRuntime(nextEnabled: boolean) {
  const changed = enabled !== nextEnabled
  enabled = nextEnabled
  if (enabled) {
    // Steam may load the launch modules after settings have been read. Keep
    // retrying independently of the button glyph and device artwork settings.
    if (reconcileTimer === null) {
      reconcileTimer = setInterval(() => {
        try {
          if (runtime) runtime.reconcile()
          else installLaunchAnimationPatch()
        } catch (error) {
          console.warn("DeckyZone: couldn't restore launch artwork", error)
        }
      }, RECONCILE_INTERVAL_MS)
    }
    if (runtime) runtime.reconcile()
    else installLaunchAnimationPatch()
  } else {
    if (reconcileTimer !== null) {
      clearInterval(reconcileTimer)
      reconcileTimer = null
    }
    runtime?.cleanup()
    runtime = undefined
  }
  if (changed) {
    for (const listener of listeners) {
      listener()
    }
  }
}
