import { expect, mock, test } from 'claude-code/testing'
import type { Plugin } from 'claude-code/testing'

const SITE = {
  plugin: 'draftmaru',
  component: 'Pane',
  requestId: 'draftmaru-status',
  props: { title: 'Draftmaru', isFocused: false, bodyColumns: 40, placement: 'dock', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const
const CONNECTED = {
  ready_for_work: true,
  guidance: 'Workspace, server, plugin, and profile are ready.',
  connected_sessions: [{ file_key: 'k', file_name: 'Shop\u001b[31m', page_id: '1:2', page_name: 'Checkout', selection_total: 3, active_operation: { key: 'read-1' } }],
}

const answer = (stdout: string, exitCode = 0) => ({
  value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
})
const command = (name: string) => ({
  command: name, args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 },
} as const)
const start = { cwd: '/', surface: 'desktop', isInteractive: true } as const

test('the command shows the open file, page and running task on every surface', async ($, on) => {
  const commands: (readonly string[])[] = []
  on('command.register', () => ({ value: { command: 'draftmaru-status' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('process.run', (_, e) => {
    commands.push(e.argv)
    return answer(JSON.stringify(CONNECTED))
  })
  await $.session.start(start)
  await $.command.run(command('draftmaru-status'))
  expect(commands[0]?.slice(-1)).toEqual(['setup-status'])
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...SITE, surface })
    for (const words of [/^Connected to Figma$/, /^Shop\[31m$/, /^Page: Checkout$/, /^Selected layers: 3$/, /^Running: read-1$/]) {
      expect(await ui.find({ type: 'Text', text: words })).toBeDefined()
    }
    expect(await ui.find({ type: 'Button' })).toBeUndefined()
    await ui.unmount()
  }
})

test('without a connection it says what to do next', async ($, on) => {
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('process.run', () => answer(JSON.stringify({ ready_for_work: false, guidance: 'Open the plugin.', connected_sessions: [] })))
  await $.command.run(command('draftmaru-status'))
  const ui = await $.ui.mount({ ...SITE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Not connected to Figma$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Open the plugin\.$/ })).toBeDefined()
  await ui.unmount()
})

test('a failed read is shown, not thrown', async ($, on) => {
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('process.run', () => answer('', 1))
  await $.command.run(command('draftmaru-status'))
  const ui = await $.ui.mount({ ...SITE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /could not be read/ })).toBeDefined()
  await ui.unmount()
})

// The kit's own `$` closes no pane, so a second plugin does it.
const closer: Plugin = {
  name: 'closer',
  register(on) {
    on('command.run', { command: 'closer' }, async $ => {
      await $.ui.close({ id: 'draftmaru-status' })
      return { text: '' }
    })
  },
}

test('it reads again while the pane is open and stops when it closes', { plugins: [closer] }, async ($, on) => {
  const clock = mock.clock(on)
  let reads = 0
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('process.run', () => {
    reads += 1
    return answer(JSON.stringify(CONNECTED))
  })
  await $.command.run(command('draftmaru-status'))
  expect(reads).toBe(1)
  await clock.advance(5000)
  expect(reads).toBe(2)
  await $.command.run(command('closer'))
  await clock.advance(20000)
  expect(reads).toBe(2)
})
