import { useEffect, useState } from 'react';
import { QueryClient, useQuery } from '@tanstack/react-query';

const empty = { status: 'offline', selection: [], selectionTotal: 0, diagnostics: null };
const states = new Set(['live', 'offline', 'busy', 'uncertain']);
const nonempty = value => typeof value === 'string' && value.trim() ? value : '';

export function useRelaySnapshot(send) {
  const [client] = useState(() => new QueryClient());
  const [channel] = useState(() => {
    const nonce = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
    const scope = { nonce, key: ['viewer', nonce], session: null, fileKey: '', complete: null };
    scope.petRequest = (operation, value) => {
      if (scope.session) send({type:'workspace-pet', operation, value, workspaceSession:scope.session,
        requestId:nonce, fileKey:scope.fileKey || null});
    };
    scope.acceptsPet = msg => msg?.type === 'workspace-pet-response' && scope.session &&
      msg.workspaceSession === scope.session && msg.requestId === nonce;
    return scope;
  });
  useEffect(() => {
    function receive(event) {
      const msg = event.data?.pluginMessage;
      if (msg?.type !== 'workspace-relay-viewer-state' || msg.requestId !== channel.nonce ||
          !states.has(msg.status) || typeof msg.workspaceSession !== 'string' ||
          !/^[A-Za-z0-9_-]{1,160}$/.test(msg.workspaceSession) ||
          (channel.session && channel.session !== msg.workspaceSession)) return;
      if (!msg.file || (msg.file.key !== null && typeof msg.file.key !== 'string') ||
          !msg.page || (msg.page.id !== null && typeof msg.page.id !== 'string')) return;
      channel.session = msg.workspaceSession;
      channel.fileKey = nonempty(msg.file.key);
      const selection = Array.isArray(msg.selection) ? msg.selection.slice(0,__FLOW_MAX_NODES__).filter(item =>
        typeof item?.id === 'string' && typeof item?.type === 'string' && typeof item?.name === 'string') : [];
      const rawDiag = msg.diagnostics && typeof msg.diagnostics === 'object' ? msg.diagnostics : null;
      const diagnostics = rawDiag ? {
        reason: nonempty(rawDiag.reason),
        code: nonempty(rawDiag.code),
        port: typeof rawDiag.port === 'number' && Number.isInteger(rawDiag.port) ? String(rawDiag.port) : nonempty(rawDiag.port),
        pluginId: nonempty(rawDiag.pluginId),
        generation: nonempty(rawDiag.generation),
        runtimeStatus: nonempty(rawDiag.runtimeStatus),
      } : null;
      const rawDetail = msg.resultDetail && typeof msg.resultDetail === 'object' ? msg.resultDetail : null;
      const counted = Number.isInteger(rawDetail?.failed) && Number.isInteger(rawDetail?.total) &&
        rawDetail.failed > 0 && rawDetail.failed <= rawDetail.total;
      const preference = msg.locale === null ? 'auto' : window.FlowUI.locales.includes(msg.locale) ? msg.locale : null;
      const snapshot = {
        status:msg.status, file:msg.file, page:msg.page, selection,
        selectionTotal:Number.isInteger(msg.selectionTotal) ? Math.max(selection.length,msg.selectionTotal) : selection.length,
        selectionTruncated:msg.selectionTruncated === true,
        lastOkAt:nonempty(msg.lastOkAt), lastResult:['ok','partial','error','uncertain'].includes(msg.lastResult) ? msg.lastResult : null,
        profile:msg.profile && typeof msg.profile === 'object' ? msg.profile : null,
        diagnostics,
        localePreference:preference ?? client.getQueryData(channel.key)?.localePreference ?? 'auto',
        error:nonempty(msg.error),
        resultDetail:counted ? {failed:rawDetail.failed, total:rawDetail.total}
          : rawDetail ? {code:nonempty(rawDetail.code), message:nonempty(rawDetail.message).slice(0, 240)} : null,
      };
      const locale = preference === 'auto' ? window.FlowUI.automaticLocale : preference;
      if (locale && locale !== window.FlowUI.locale) window.FlowUI.setLocale(locale);
      // Selection changes can arrive between polls. Publish them immediately.
      client.setQueryData(channel.key, snapshot);
      channel.complete?.();
    }
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  }, [channel, client]);

  const query = useQuery({
    queryKey: channel.key,
    queryFn: ({signal}) => new Promise((resolve, reject) => {
      const finish = error => {
        clearTimeout(timer);
        signal.removeEventListener('abort', abort);
        channel.complete = null;
        if (error) reject(error);
        else resolve(client.getQueryData(channel.key));
      };
      const abort = () => finish(new Error('Viewer closed'));
      const timer = setTimeout(() => finish(new Error('No host update')), 5000);
      signal.addEventListener('abort', abort, {once:true});
      channel.complete = () => finish();
      send(channel.session ? {type:'workspace-control-tick', workspaceSession:channel.session, fileKey:channel.fileKey}
        : {type:'workspace-home-ready', locale:window.FlowUI.locale, requestId:channel.nonce});
    }),
    retry:false, refetchInterval:1000, refetchIntervalInBackground:true, refetchOnWindowFocus:false,
    refetchOnReconnect:false, networkMode:'always', gcTime:0,
  }, client);
  // A silent host keeps its last snapshot, marked stale with the time it was last confirmed.
  const state = !query.data ? empty : query.isError ? {...query.data, staleSince:query.dataUpdatedAt} : query.data;
  function selectLocale(locale) {
    if (channel.session) send({type:'workspace-locale', workspaceSession:channel.session,
      requestId:channel.nonce, fileKey:channel.fileKey || null, locale});
  }
  return {state, selectLocale, canSelectLocale:Boolean(channel.session),
    petRequest:channel.petRequest, acceptsPet:channel.acceptsPet};
}
