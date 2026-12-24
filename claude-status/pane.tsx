// A read-only view for Claude Code. Draftmaru works the same without it: it only shows what `setup-status` prints.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, Timer } from 'claude-code'

import type { Status } from './state'

const PANE = 'draftmaru-status'
const PERIOD_MS = 5000
const status = atom({ plugin: 'draftmaru', key: 'status' } as const, null, { shape: 'status-1' })

// Names come from Figma files, so only their printable text is drawn.
const text = (value: unknown) => (typeof value === 'string' ? value.replace(/\p{C}/gu, '') : '')

export function parse(stdout: string): Status {
  const reply = JSON.parse(stdout) as Record<string, any>
  const rows: Record<string, any>[] = Array.isArray(reply.connected_sessions) ? reply.connected_sessions : []
  return {
    headline: rows.length > 0 ? 'Connected to Figma' : 'Not connected to Figma',
    detail: reply.ready_for_work === true ? '' : text(reply.guidance),
    files: rows.map(row => ({
      file: text(row.file_name) || text(row.file_key),
      page: text(row.page_name) || text(row.page_id),
      selected: Number(row.selection_total) || 0,
      running: text(row.active_operation?.key),
    })),
  }
}

async function refresh($: EngineInterface) {
  let next: Status
  try {
    const run = await $.process.run(['python3', '-B', `${$.plugin.root}/tools/figma_control.py`, 'setup-status'], { timeoutMs: 15000 })
    next = parse(run.stdout)
  } catch {
    next = { headline: 'The status could not be read', detail: 'Draftmaru needs Python 3.13 or newer as python3.', files: [] }
  }
  await update($, status, () => next)
}

export const register: Register = on => {
  let timer: Timer | undefined
  let isReading = false

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: PANE, description: 'Show the open Figma file, page and connection of Draftmaru' })
    return next(e)
  })

  on('command.run', { command: PANE }, async $ => {
    await refresh($)
    const { isPlaced } = await $.ui.open({ id: PANE, title: 'Draftmaru' })
    timer?.cancel()
    if (!isPlaced) {
      const now = await read($, status)
      return { text: [now?.headline, ...(now?.files ?? []).map(row => `${row.file} / ${row.page}`), now?.detail].filter(Boolean).join('\n') }
    }
    timer = $.clock.every(PERIOD_MS, async () => {
      if (isReading) return
      isReading = true
      try {
        await refresh($)
      } finally {
        isReading = false
      }
    })
    return { text: 'Draftmaru status opened.' }
  })

  on('ui.close', { id: PANE }, async ($, e, next) => {
    timer?.cancel()
    timer = undefined
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    const now = await read($, status)
    return (
      <Box flexDirection="column" gap={1}>
        <Text bold>{now?.headline ?? 'Reading the status'}</Text>
        {(now?.files ?? []).map(row => (
          <Box flexDirection="column">
            <Text>{row.file}</Text>
            <Text dimColor>Page: {row.page}</Text>
            <Text dimColor>Selected layers: {String(row.selected)}</Text>
            <Text dimColor>{row.running ? `Running: ${row.running}` : 'No task is running'}</Text>
          </Box>
        ))}
        {now?.detail ? <Text dimColor>{now.detail}</Text> : null}
      </Box>
    )
  })
}
