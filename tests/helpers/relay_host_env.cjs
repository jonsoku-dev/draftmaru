'use strict';

/* The workspace_host.js globals that workspace_control.js reads on every tick. */
module.exports = env => Object.assign(env, {
  workspaceRelayStatus: 'offline', workspaceRelayError: null, workspaceRelayLastResult: null, workspaceRelayLastOkAt: null,
  workspaceProfile: null,
  workspaceRelayIdentity: () => null,
  workspaceRelayContext: () => ({session_id: 's', file_key: env.figma.fileKey, page_id: env.figma.currentPage?.id || null, user_id: null, selection: []}),
  workspaceRelayViewerState() {},
  workspaceRelayPushLog() {},
  ...env,
});
