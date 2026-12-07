import { Dropdown, findModule, findVar, Focusable, type FocusableProps, IconsModule, SidebarNavigation } from '@decky/ui'
import { findSteamValue } from '../utils/steamModule'
import { steamBetaMappingClasses } from './steamBetaClasses'
import type { ComponentProps, ComponentType, ReactNode, Ref } from 'react'

export type NavHandle = {
  TakeFocus: (direction?: number) => boolean
  ParentTakeFocus: (direction?: number) => boolean
  BHasFocus: () => boolean
}
export const MappingFocusable = Focusable as ComponentType<FocusableProps & {
  focusable?: boolean
  autoFocus?: boolean
  navRef?: Ref<NavHandle | null>
}>

export const MappingSidebar = SidebarNavigation as ComponentType<Omit<ComponentProps<typeof SidebarNavigation>, 'pages'> & {
  pages: Array<ComponentProps<typeof SidebarNavigation>['pages'][number] | 'spacer'>
  eInitialFocus?: number
}>

export const MappingDropdown = Dropdown as ComponentType<ComponentProps<typeof Dropdown> & { controlled?: boolean }>

export const sidebarFocus = findSteamValue((value) => (
  typeof value?.k_EPagedSettingsInitialFocus_PageContent === 'number'
)) as { k_EPagedSettingsInitialFocus_PageContent: number } | undefined

export const MappingFocusGroup = findSteamValue((value) => {
  const source = value?.render?.toString()
  return source?.includes('onExplicitFocusLevelChanged') && source.includes('navRefPanel')
}) as typeof MappingFocusable | undefined

const NativePagedPage = findSteamValue<ComponentType<{ children: ReactNode }>>((value) => {
  const source = typeof value === 'function' ? value.toString() : ''
  return source.includes('"GamepadPagedSettingsPage"')
    || (source.includes('GamepadPagedSettingsPage') && source.includes('padForFooter'))
})

const useHeaderTitle = findSteamValue((value) => {
  const source = typeof value === 'function' ? value.toString() : ''
  return source.includes('.m_TitleText') && source.includes('.Set(')
}) as ((title: string, owner: string) => void) | undefined

const useHeaderInteractionSuppressed = findSteamValue((value) => {
  const source = typeof value === 'function' ? value.toString() : ''
  return source.includes('.m_bSuppressInteraction') && source.includes('.Set(')
}) as ((suppressed: boolean, owner: string) => void) | undefined

export function MappingGamePage({ title, children }: { title: string; children: ReactNode }) {
  useHeaderTitle?.(title, 'DeckyZoneControllerMapping')
  useHeaderInteractionSuppressed?.(true, 'DeckyZoneControllerMapping')
  return NativePagedPage ? <NativePagedPage>{children}</NativePagedPage> : <>{children}</>
}

export function getMappingUi() {
  const betaClasses = typeof findVar === 'function' ? steamBetaMappingClasses : undefined
  const glyphClasses = findModule((m) => typeof m?.SectionGlyph === 'string' && typeof m?.ControllerIcon === 'string')
  const Section = findSteamValue<ComponentType<{ label: ReactNode; children: ReactNode }>>((value) => {
    const source = typeof value === 'function' ? value.toString() : ''
    return source.includes('"DialogSettingsSection"')
      || (source.includes('DialogSettingsSection') && source.includes('labelId'))
  })
  const bindingClasses: Record<string, string> = findModule((m) => (
    typeof m?.BindingButtons === 'string'
    && typeof m?.BindingButton === 'string'
    && typeof m?.BindingOptionsButton === 'string'
  )) ?? betaClasses?.bindings ?? {}
  const classes: Record<string, string> = findModule((m) => (
    typeof m?.ChooseBindingContainer === 'string'
    && typeof m?.CardinalButtonGroup === 'string'
    && typeof m?.KeyboardKey === 'string'
  )) ?? betaClasses?.picker ?? {}
  const Page = findSteamValue((value) => {
    const source = value?.render?.toString()
    return source?.includes('dialogContentPadding') && (source.includes('GamepadPageDialogContent')
      || (source.includes('contentMaxWidth') && source.includes('horizontal') && source.includes('vertical')))
  }) as ComponentType<{
    children: ReactNode
    scrollable: boolean
    dialogContentPadding: string
    contentMaxWidth: string
    headerVisibility: string
  }> | undefined
  return { classes, bindingClasses, glyphClass: (glyphClasses?.SectionGlyph as string | undefined) ?? betaClasses?.glyph, Page, Section }
}

export const ABXYButton = IconsModule?.ABXYButton as ComponentType<{ button: string }> | undefined
export const DirectionalButton = IconsModule?.DirectionalButton as ComponentType<{ direction: string }> | undefined
export const Carat = IconsModule?.Carat as ComponentType<{ direction: string }> | undefined
export const SettingsIcon = IconsModule?.Settings as ComponentType | undefined
export const GenericGamepad = IconsModule?.GenericGamepad as ComponentType<{ className?: string; 'aria-hidden'?: boolean }> | undefined
export const WholeMouseImage = IconsModule?.WholeMouseImage as ComponentType | undefined
