export type FigmaFile = { file: string; page: string; selected: number; running: string }

export type Status = { headline: string; detail: string; files: FigmaFile[] }

declare module 'claude-code' {
  interface PluginState {
    draftmaru: { status: Shaped<Status | null> }
  }
}
