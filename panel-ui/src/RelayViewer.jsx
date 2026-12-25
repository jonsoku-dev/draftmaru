import React from 'react';
import { useRelaySnapshot } from './useRelaySnapshot.js';
import RelaySelection from './RelaySelection.jsx';
import { LanguageSelect } from './components.jsx';
import { Circle, FileText, Layers3, Radio } from 'lucide-react';
import './styles/relay.css';
import { panelDesignMetrics } from './panelContracts.mjs';
import PetRoom from './PetRoom.jsx';
import CodexPrompt from './CodexPrompt.jsx';
import { codexGuide, codexSuggestions } from './codexGuide.mjs';
import { nonempty as text } from './browserUtils.mjs';
const diagReasons = new Set(['missing-control-config', 'server-unreachable', 'stale-runtime', 'stale-server', 'file-key-unavailable',
  'control-auth-rejected', 'control-request-rejected', 'context-mismatch', 'plugin-error']);
// The captions of these reasons send the user to Connection details for the cause.
const causeInDetails = new Set(['control-request-rejected', 'plugin-error']);
const attentionResults = new Set(['partial', 'error', 'uncertain']);
const resultCodes = new Set(['profile-save-failed', 'profile-storage-unavailable', 'native-task-failed']);
const connectionCodes = new Set(['payload-limit-exceeded', 'relay-context-unavailable']);

export default function RelayViewer({ locale, t, send, model }) {
  const channel = useRelaySnapshot(send);
  const { state, selectLocale, canSelectLocale } = channel;

  const stale = Boolean(state.staleSince);
  // A silent host may still be running or may have applied the change, so never present it as running or retryable.
  const unconfirmed = stale && (state.status === 'busy' || state.status === 'uncertain' || state.lastResult === 'uncertain');
  const statusKey = state.status === 'busy' ? 'running' : state.status === 'live' ? 'connected' : state.status;
  const headlineKey = unconfirmed ? 'unconfirmed' : stale ? 'stale' : statusKey;
  const diag = state.diagnostics;
  const diagReason = diag && diagReasons.has(diag.reason) ? diag.reason : null;
  const captionText = diagReason
    ? t(`relay.diag.${diagReason}`, diagReason === 'server-unreachable' ? { port: text(diag.port) || t('relay.unknown') } : undefined)
    : t(`relay.caption.${unconfirmed ? 'unconfirmed' : statusKey}`);
  const target = { port: text(diag?.port) || t('relay.unknown'), pluginId: text(diag?.pluginId) || t('relay.unknown'),
    failed: state.resultDetail?.failed, total: state.resultDetail?.total };
  const found = codexGuide(state);
  // A connection problem is explained first, but it must not hide that the last result is unconfirmed.
  const alsoUnconfirmed = state.lastResult === 'uncertain' && found?.key !== 'result-unconfirmed';
  const guide = found && { say: t(`relay.guide.${found.key}`, target) + (alsoUnconfirmed ? ` ${t('relay.result.uncertain')}.` : ''), prompt: found.prompt ? t(`relay.prompt.${found.key}`, target) : '' };
  const suggestions = codexSuggestions(state).map((key) => t(`relay.suggest.${key}`));
  const result = attentionResults.has(state.lastResult) ? state.lastResult : null;
  const detail = state.resultDetail;
  const recorded = detail?.code === 'platform-review' && /^[01-]{3}$/.test(detail.message) ? detail.message : null;
  const resultKey = resultCodes.has(detail?.code) ? `relay.detail.${detail.code}` : '';
  const resultDetail = !result ? ''
    : detail?.total ? t('relay.result.items', { failed: detail.failed, total: detail.total })
    : resultKey ? t(resultKey) : text(detail?.message);
  // A live result post can repeat its detail in the error field.
  const detailError = state.status === 'live' ? '' : state.error;
  const connectionDetail = connectionCodes.has(diag?.code) ? t(`relay.detail.${diag.code}`)
    : diagReason && !causeInDetails.has(diagReason) ? '' : detailError;
  const resultDiagnostic = resultKey && text(detail?.message);
  const observedAt = Date.parse(state.lastOkAt);
  const detected = state.profile?.needsSetup === false &&
    state.profile.declared?.plan === 'unknown' && state.profile.declared?.seat === 'unknown';
  const profileLabel = (field) => {
    const choice = text(state.profile.declared?.[field]);
    if (!choice || choice === 'unknown') return t('relay.profile.unknown');
    const key = `workspace.profile.${field}.${choice}`;
    const label = t(key);
    return label === key ? choice : label;
  };
  const hasDiagMeta = Boolean(diag && (text(diag.pluginId) || text(diag.port) || text(diag.generation)));
  const selected = state.selection;
  const selectionLabel = selected.length
    ? selected.map((item) => text(item?.name) || text(item?.type) || t('relay.selection.unnamed')).join(', ')
    : t('relay.selection.none');
  const displayedSelection = state.selectionTruncated
    ? t('relay.selection.truncated', { shown: selected.length, total: state.selectionTotal })
    : selectionLabel;
  const renderDetails = () => (
    <main className="relay-view" lang={locale}>
      <section className="relay-card" aria-label={t('relay.title')}>
        <div className="relay-content">
          <div className="relay-heading">
            <h1>{t(`relay.headline.${headlineKey}`)}</h1>
            <span className="relay-status" data-state={stale ? 'stale' : state.status} role="status">
              <Circle size={panelDesignMetrics.iconTiny} fill="currentColor" aria-hidden="true" />{t(`relay.status.${stale ? 'stale' : statusKey}`)}
            </span>
          </div>
          <p className="relay-caption">{captionText}</p>
          {guide?.prompt && <CodexPrompt prompt={guide.prompt} t={t} />}
          {/* Always mounted so identical polls never re-announce it; empty means nothing needs attention.
              The inset lives on the child, so an empty region has no box even under a stale [data-result] style. */}
          <p className="relay-result" role="status" data-result={result || undefined}>
            {result && <span>{t(`relay.result.${result}`) + (resultDetail ? ` · ${resultDetail}` : '')}</span>}
          </p>
          {recorded && <p role="status">{t('relay.review.recorded')} · {['Web','iOS','Android'].map((name,index) =>
            name + ' ' + t(recorded[index] === '1' ? 'relay.review.passed' : recorded[index] === '0' ? 'relay.review.failed' : 'relay.review.missing')).join(' · ')}</p>}
          {stale && <p className="relay-stale">{t('relay.stale', { time: new Date(state.staleSince).toLocaleTimeString(locale) })}</p>}
          <div className="relay-context-row">
            <span><FileText size={panelDesignMetrics.iconMedium} aria-hidden="true" />{t('relay.file')}</span>
            <strong title={state.file?.name || ''}>{text(state.file?.name) || t('relay.unknown')}</strong>
          </div>
          <div className="relay-context-row">
            <span><Layers3 size={panelDesignMetrics.iconMedium} aria-hidden="true" />{t('relay.page')}</span>
            <strong title={state.page?.name || ''}>{text(state.page?.name) || t('relay.unknown')}</strong>
          </div>
          <div className="relay-context-row relay-selection">
            <span><Radio size={panelDesignMetrics.iconMedium} aria-hidden="true" />{t('relay.selection.title')}</span>
            <strong title={selectionLabel}>{displayedSelection}</strong>
          </div>
        </div>
        <footer className="relay-footer">
          <details>
            <summary>{t('relay.disclosure')}</summary>
            <div className="relay-details">
              {selected.length > 0 && <RelaySelection selection={selected} t={t} />}
              {state.profile && <p>{detected ? t('relay.profileDetected') : t('relay.profile', { plan: profileLabel('plan'), seat: profileLabel('seat') })}</p>}
              {state.profile?.needsSetup && <p>{t('relay.profileNeedsSetup')}</p>}
              {state.profile && <p>{t(`relay.storage.${state.profile.storage === 'local' ? 'local' : 'session'}`)}</p>}
              {Number.isFinite(observedAt) && <p>{t('relay.lastResult', { time: new Date(observedAt).toLocaleString(locale) })}</p>}
              {state.lastResult === 'ok' && <p>{t('relay.result.ok')}</p>}
              {connectionDetail && <p>{connectionDetail}</p>}
              {resultDiagnostic && <details><summary>{t('relay.detail.technical')}</summary><p>{resultDiagnostic}</p></details>}
              {hasDiagMeta && <p>{text(diag.alias)
                ? t('relay.diag.metaAlias', { alias: text(diag.alias), pluginId: text(diag.pluginId) || t('relay.unknown'), port: text(diag.port) || t('relay.unknown'), generation: text(diag.generation) || t('relay.unknown') })
                : t('relay.diag.meta', { pluginId: text(diag.pluginId) || t('relay.unknown'), port: text(diag.port) || t('relay.unknown'), generation: text(diag.generation) || t('relay.unknown') })}</p>}
              {!selected.length && !state.profile && !Number.isFinite(observedAt) && state.lastResult !== 'ok' &&
                !connectionDetail && !resultDiagnostic && !hasDiagMeta && <p>{t('relay.noDetails')}</p>}
            </div>
          </details>
          <LanguageSelect id="relay-locale" value={state.localePreference ?? 'auto'}
            onChange={selectLocale} automatic disabled={!canSelectLocale} />
        </footer>
      </section>
    </main>
  );
  if (!model?.petRoom) return renderDetails();
  return <PetRoom catalog={model.petRoom} channel={channel} t={t} locale={locale}
    status={t(`relay.status.${stale ? 'stale' : statusKey}`)}
    headline={t(`relay.headline.${headlineKey}`)} attention={result && t(`relay.result.${result}`)} guide={guide} suggestions={suggestions}
    selection={displayedSelection} renderDetails={renderDetails} />;
}
