import { useEffect, useState } from 'react';
import { QueryClient, useQuery } from '@tanstack/react-query';
import { relayControlRequests } from './controlRelay.mjs';

const emptyStats = { completed: 0, reads: 0, edits: 0, errors: 0 };
const empty = { status: 'offline', selection: [], selectionTotal: 0, diagnostics: null, canvas: null, relayLog: [], relayStats: emptyStats };
const states = new Set(['live', 'offline', 'busy', 'uncertain']);
const logPhases = new Set(['connect', 'start', 'done', 'partial', 'error', 'retry']);
const logCategories = new Set(['inspect', 'fast-read', 'edit', 'refactor', 'tokens', 'review', 'import', 'sync', 'overlay', 'navigate', 'profile', 'relay']);
const layoutModes = new Set(['HORIZONTAL', 'VERTICAL', 'GRID']);
const layoutWraps = new Set(['WRAP', 'NO_WRAP']);
const layoutSizingModes = new Set(['FIXED', 'HUG', 'FILL']);
const hexColor = /^#[0-9A-Fa-f]{6}$/;
const nonempty = value => typeof value === 'string' && value.trim() ? value : '';
const wholeNumber = value => typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null;
const cleanHex = value => typeof value === 'string' && hexColor.test(value) ? value.toUpperCase() : null;
const finiteNumber = value => typeof value === 'number' && Number.isFinite(value) ? value : null;

function sanitizeVariantProperties(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const out = {};
  let count = 0;
  for (const [k, v] of Object.entries(raw)) {
    if (count >= 6) break;
    const key = nonempty(k).trim().slice(0, 40);
    const val = nonempty(v).trim().slice(0, 40);
    if (key && val && key !== '__proto__' && key !== 'constructor' && key !== 'prototype') {
      out[key] = val;
      count++;
    }
  }
  return count > 0 ? out : null;
}

function sanitizeFocus(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const id = nonempty(raw.id).slice(0, 200);
  const type = nonempty(raw.type).slice(0, 80);
  if (!id || !type) return null;
  const rawFontSize = finiteNumber(raw.fontSize);
  const rawRadius = finiteNumber(raw.cornerRadius);
  const rawGap = finiteNumber(raw.itemSpacing);
  const rawCounterGap = finiteNumber(raw.counterAxisSpacing);
  const rawGridColGap = finiteNumber(raw.gridColumnGap);
  const rawGridRowGap = finiteNumber(raw.gridRowGap);
  const rawStrokeWeight = finiteNumber(raw.strokeWeight);
  const gridColumnCount = wholeNumber(raw.gridColumnCount);
  const gridRowCount = wholeNumber(raw.gridRowCount);
  const gridColumnGap = rawGridColGap !== null && rawGridColGap >= 0 ? Math.round(rawGridColGap * 10) / 10 : null;
  const gridRowGap = rawGridRowGap !== null && rawGridRowGap >= 0 ? Math.round(rawGridRowGap * 10) / 10 : null;
  const strokeWeight = rawStrokeWeight !== null && rawStrokeWeight >= 0 ? Math.round(rawStrokeWeight * 10) / 10 : null;
  return {
    id,
    name: typeof raw.name === 'string' ? raw.name.slice(0, 200) : '',
    type,
    width: wholeNumber(raw.width),
    height: wholeNumber(raw.height),
    x: typeof raw.x === 'number' && Number.isFinite(raw.x) ? Math.round(raw.x) : null,
    y: typeof raw.y === 'number' && Number.isFinite(raw.y) ? Math.round(raw.y) : null,
    fill: cleanHex(raw.fill),
    stroke: cleanHex(raw.stroke),
    ...(strokeWeight !== null ? { strokeWeight } : {}),
    opacity: wholeNumber(raw.opacity),
    layoutMode: typeof raw.layoutMode === 'string' && layoutModes.has(raw.layoutMode) ? raw.layoutMode : null,
    childCount: wholeNumber(raw.childCount),
    fontFamily: nonempty(raw.fontFamily).slice(0, 80) || null,
    fontStyle: nonempty(raw.fontStyle).slice(0, 80) || null,
    fontSize: rawFontSize !== null && rawFontSize > 0 ? Math.round(rawFontSize * 10) / 10 : null,
    cornerRadius: rawRadius !== null && rawRadius >= 0 ? Math.round(rawRadius * 10) / 10 : null,
    layoutWrap: typeof raw.layoutWrap === 'string' && layoutWraps.has(raw.layoutWrap) ? raw.layoutWrap : null,
    itemSpacing: rawGap !== null && rawGap >= 0 ? Math.round(rawGap * 10) / 10 : null,
    counterAxisSpacing: rawCounterGap !== null && rawCounterGap >= 0 ? Math.round(rawCounterGap * 10) / 10 : null,
    ...(gridColumnCount !== null ? { gridColumnCount } : {}),
    ...(gridRowCount !== null ? { gridRowCount } : {}),
    ...(gridColumnGap !== null ? { gridColumnGap } : {}),
    ...(gridRowGap !== null ? { gridRowGap } : {}),
    layoutSizingHorizontal: typeof raw.layoutSizingHorizontal === 'string' && layoutSizingModes.has(raw.layoutSizingHorizontal) ? raw.layoutSizingHorizontal : null,
    layoutSizingVertical: typeof raw.layoutSizingVertical === 'string' && layoutSizingModes.has(raw.layoutSizingVertical) ? raw.layoutSizingVertical : null,
    layoutGridCount: wholeNumber(raw.layoutGridCount) ?? 0,
    hasGridStyle: Boolean(raw.hasGridStyle),
    effectCount: wholeNumber(raw.effectCount) ?? 0,
    hasEffectStyle: Boolean(raw.hasEffectStyle),
    hasTextStyle: Boolean(raw.hasTextStyle),
    hasFillStyle: Boolean(raw.hasFillStyle),
    hasStrokeStyle: Boolean(raw.hasStrokeStyle),
    boundVariableCount: wholeNumber(raw.boundVariableCount) ?? 0,
    explicitModeCount: wholeNumber(raw.explicitModeCount) ?? 0,
    componentPropertyCount: wholeNumber(raw.componentPropertyCount) ?? 0,
    variantProperties: sanitizeVariantProperties(raw.variantProperties),
  };
}

function sanitizeCanvas(raw) {
  if (!raw || typeof raw !== 'object') return null;
  return {
    pageCount: wholeNumber(raw.pageCount),
    layerCount: wholeNumber(raw.layerCount),
    zoom: wholeNumber(raw.zoom),
    focus: sanitizeFocus(raw.focus),
  };
}

function sanitizeRelayLog(raw) {
  if (!Array.isArray(raw)) return [];
  const entries = [];
  for (const row of raw.slice(-24)) {
    if (!row || typeof row !== 'object') continue;
    const seq = wholeNumber(row.seq);
    const phase = typeof row.phase === 'string' && logPhases.has(row.phase) ? row.phase : '';
    const category = typeof row.category === 'string' && logCategories.has(row.category) ? row.category : '';
    if (seq === null || !phase || !category) continue;
    entries.push({
      seq,
      at: nonempty(row.at).slice(0, 40),
      phase,
      category,
      operation: nonempty(row.operation).slice(0, 48),
      target: typeof row.target === 'string' ? row.target.trim().slice(0, 80) : '',
      count: wholeNumber(row.count) ?? 0,
      total: wholeNumber(row.total) ?? 0,
      failed: wholeNumber(row.failed) ?? 0,
      code: nonempty(row.code).slice(0, 64),
    });
  }
  return entries;
}

function sanitizeRelayStats(raw) {
  if (!raw || typeof raw !== 'object') return emptyStats;
  return {
    completed: wholeNumber(raw.completed) ?? 0,
    reads: wholeNumber(raw.reads) ?? 0,
    edits: wholeNumber(raw.edits) ?? 0,
    errors: wholeNumber(raw.errors) ?? 0,
  };
}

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
        alias: nonempty(rawDiag.alias),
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
        canvas:sanitizeCanvas(msg.canvas),
        relayLog:sanitizeRelayLog(msg.relayLog),
        relayStats:sanitizeRelayStats(msg.relayStats),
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

  useEffect(() => relayControlRequests(send), [send]);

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
        : {type:'workspace-home-ready', locale:window.FlowUI.automaticLocale, requestId:channel.nonce});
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
