import React, { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CircleCheck,
  Clock3,
  FileText,
  Minus,
  Plus,
  RefreshCw,
  ScanSearch,
  UserRound,
  TriangleAlert,
} from 'lucide-react';
import { Action, Section, Notice, PreviewStrip, Disclosure } from './components.jsx';
import WorkspaceProfile, { WorkspaceHandoffHelp } from './WorkspaceProfile.jsx';
import { workspaceActivity } from './WorkspaceActivity.mjs';
import { latestFor, selectRecommendation } from './workspaceRecommendation.mjs';
export { selectRecommendation } from './workspaceRecommendation.mjs';
import { ActivitySummary, CarouselOverview, ExecutionFlows } from './WorkspaceActivity.jsx';
import { dependencyFreshness, dependencyView } from './dependencyView.mjs';
import { verifiedPresentationLink } from './carouselPresentation.mjs';
import { assetInventory } from './assetInventory.mjs';
import { assetStatuses, panelDesignMetrics, workspaceHistoryDisplay } from './panelContracts.mjs';
import {
  DETAIL_PROTOCOL,
  OPERATION_DETAIL_SCHEMA,
  buildDetailScope,
  isDetailResponseStale,
  normalizeDetailDto,
  normalizeDetailResult,
  safeOperationId,
  scopesMatch,
} from './operationDetail.mjs';

const locales = new Set(__FLOW_LOCALES__);
const historyOf = (model) => (Array.isArray(model.history) ? model.history : []);
const tasksOf = (model) => (Array.isArray(model.tasks) ? model.tasks : []);
export function workspacePreviews(task) {
  return (Array.isArray(task?.preview) ? task.preview : [])
    .filter(
      (item) =>
        item &&
        typeof item.title === 'string' &&
        typeof item.src === 'string' &&
        item.src.length <= 600000 &&
        /^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/=]+$/.test(item.src),
    )
    .slice(0, 2);
}

function AssetDisclosure({ summary, freshness, tr }) {
  const [status, setStatus] = React.useState('');
  const [kind, setKind] = React.useState('');
  const [query, setQuery] = React.useState('');
  const inventory = assetInventory(summary, { status, kind, query });
  const states = assetStatuses;
  const current = ['current', 'stale'].includes(freshness?.status) ? freshness.status : 'unverified';
  return (
    <details className="workspace-asset-list">
      <summary>
        {tr('assetTitle')} · {tr('assetProblems', {count: inventory.problems})}
      </summary>
      <p role="status" data-state={current}>{tr('assetFreshness.' + current)}</p>
      {current === 'stale' && <p>{(freshness.changed || []).join(', ')}</p>}
      <label>{tr('assetSearch')}<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>{tr('assetKind')}<select value={kind} onChange={event => setKind(event.target.value)}>
        <option value="">{tr('assetAllKinds')}</option>
        {Object.keys(inventory.counts).map(value => <option key={value} value={value}>{tr('assetKind.' + value)} · {inventory.counts[value]}</option>)}
      </select></label>
      <label>
        {tr('assetStatus')}
        <select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">{tr('assetAllStatuses')}</option>
          {states.map((item) => (
            <option key={item} value={item}>
              {tr('assetStatus.' + item)}
            </option>
          ))}
        </select>
      </label>
      {inventory.empty && <p>{tr('assetEmpty')}</p>}
      {!inventory.empty && !inventory.rows.length && <p>{tr('assetNoMatches')}</p>}
      <ul>
        {inventory.rows.map((row) => (
          <li key={row.ref + row.status}>
            {row.ref} · {tr('assetKind.' + row.kind)} · {tr('assetStatus.' + row.status)} · {row.source}
          </li>
        ))}
      </ul>
    </details>
  );
}

function DependencyText({ tasks, selected, retired, onSelect, tr }) {
  const heading = useRef(null);
  useEffect(() => { heading.current?.focus(); }, [selected]);
  const view = dependencyView(tasks, selected, tr);
  const freshness = dependencyFreshness(tasks, Array.isArray(retired) ? retired : []);
  const related = freshness.labels.filter((label) => label.task_key === selected || label.dependency === selected);
  const missing = related.filter(row => row.task_key === selected && !tasks.some(task => task.key === row.dependency))
    .map(row => ({role:'predecessor', key:row.dependency, title:row.dependency, unavailable:true}));
  const rows = [...new Map([...view.predecessors, ...missing, ...view.successors].map(row => [row.role + ':' + row.key, row])).values()];
  const before = rows.filter(row => row.role === 'predecessor'), after = rows.filter(row => row.role === 'successor');
  const height = Math.max(panelDesignMetrics.dependencyGraphMinHeight,
    Math.max(before.length, after.length) * panelDesignMetrics.dependencyGraphRowPitch + panelDesignMetrics.dependencyGraphOuterPadding);
  const title = key => tasks.find(task => task.key === key)?.title || key;
  const label = value => value.length > panelDesignMetrics.dependencyGraphLabelLimit
    ? value.slice(0, panelDesignMetrics.dependencyGraphLabelLimit - 1) + '…' : value;
  const graphWidth = panelDesignMetrics.dependencyGraphWidth;
  const sideNodeWidth = panelDesignMetrics.dependencyGraphSideNodeWidth;
  const centerNodeWidth = panelDesignMetrics.dependencyGraphCenterNodeWidth;
  const nodeHeight = panelDesignMetrics.dependencyGraphNodeHeight;
  const nodeTop = panelDesignMetrics.dependencyGraphNodeTop;
  const textBaseline = panelDesignMetrics.dependencyGraphTextBaseline;
  const nodeRadius = panelDesignMetrics.dependencyGraphNodeRadius;
  const arrowSize = panelDesignMetrics.dependencyGraphArrowViewSize;
  const arrowAnchor = panelDesignMetrics.dependencyGraphArrowAnchor;
  const arrowCenter = panelDesignMetrics.dependencyGraphArrowCenter;
  const arrowMarkerSize = panelDesignMetrics.dependencyGraphArrowMarkerSize;
  const origin = panelDesignMetrics.coordinateOrigin;
  const centerX = (graphWidth - centerNodeWidth) / 2;
  const rightX = graphWidth - sideNodeWidth;
  const rowTop = index => nodeTop + index * panelDesignMetrics.dependencyGraphRowPitch;
  const rowCenter = index => rowTop(index) + nodeHeight / 2;
  const rowLabelY = index => rowTop(index) + textBaseline;
  const centerY = height / 2;
  const marker = React.useId().replace(/:/g, '');
  return (
    <div className="workspace-dependency-view">
      <h3 tabIndex={-1} ref={heading}>{tr('dependencySelected', {title:title(selected)})}</h3>
      <svg className="workspace-dependency-graph" aria-hidden="true" viewBox={`${origin} ${origin} ${graphWidth} ${height}`}>
        <defs><marker id={marker} viewBox={`${origin} ${origin} ${arrowSize} ${arrowSize}`} refX={arrowAnchor} refY={arrowCenter} markerWidth={arrowMarkerSize} markerHeight={arrowMarkerSize} orient="auto"><path d={`M ${origin} ${origin} L ${arrowSize} ${arrowCenter} L ${origin} ${arrowSize} z`} /></marker></defs>
        {[before, after].map((items, side) => items.map((item, index) => {
          const boxX = side ? rightX : origin;
          const fromX = side ? centerX + centerNodeWidth : sideNodeWidth;
          const toX = side ? rightX : centerX;
          const fromY = side ? centerY : rowCenter(index);
          const toY = side ? rowCenter(index) : centerY;
          return <g key={item.role + item.key}>
            <line x1={fromX} y1={fromY} x2={toX} y2={toY} markerEnd={`url(#${marker})`} />
            <rect x={boxX} y={rowTop(index)} width={sideNodeWidth} height={nodeHeight} rx={nodeRadius} />
            <text x={boxX + sideNodeWidth / 2} y={rowLabelY(index)} textAnchor="middle">{label(item.title)}</text>
          </g>;
        }))}
        <rect className="selected" x={centerX} y={centerY - nodeHeight / 2} width={centerNodeWidth} height={nodeHeight} rx={nodeRadius} />
        <text x={centerX + centerNodeWidth / 2} y={centerY + textBaseline - nodeHeight / 2} textAnchor="middle">{label(title(selected))}</text>
      </svg>
      <details><summary>{tr('dependencyEvidence')}</summary><ol className="workspace-dependency-text">
        {view.text.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ol></details>
      <ul className="workspace-dependency-state">
        {related.map((label, index) => (
          <li key={label.task_key + label.dependency + index} data-state={label.state}>
            {title(label.dependency)} → {title(label.task_key)} · {tr('dependencyState.' + label.state)}
          </li>
        ))}
      </ul>
      {rows.map((item) => (
        <button type="button" key={item.role + item.key} disabled={item.unavailable} onClick={() => onSelect(item.key)}>
          {tr('dependencyRole.' + item.role)} · {item.title}
        </button>
      ))}
    </div>
  );
}

function EventIcon({ status, ...props }) {
  const Icon =
    status === 'failed'
      ? TriangleAlert
      : status === 'verified'
        ? CircleCheck
        : status === 'finished'
          ? Check
          : status === 'requested'
            ? Clock3
            : FileText;
  return <Icon size={panelDesignMetrics.iconStandard} strokeWidth={panelDesignMetrics.iconStrokeStandard} aria-hidden="true" {...props} />;
}

const KNOWN_JOURNAL_PHASES = new Set(workspaceHistoryDisplay.phases);
const KNOWN_DIFF_REASONS = new Set(workspaceHistoryDisplay.diffReasons);
const KNOWN_UNAVAILABLE_REASONS = new Set(workspaceHistoryDisplay.unavailableReasons);
const KNOWN_ERROR_REASONS = new Set(workspaceHistoryDisplay.errorReasons);
const KNOWN_FAILURE_CODES = new Set(workspaceHistoryDisplay.failureCodes);
const KNOWN_FAILURE_ACTIONS = new Set(workspaceHistoryDisplay.failureActions);

function journalPhaseLabel(phase, tr) {
  return tr('journalPhase.' + (KNOWN_JOURNAL_PHASES.has(phase) ? phase : workspaceHistoryDisplay.fallbacks.unknown));
}

function diffReasonText(reason, tr) {
  if (KNOWN_DIFF_REASONS.has(reason)) return tr('journalDiffReason.' + reason);
  return reason ? tr('journalDetailErrorCode', { code: reason }) : tr('journalDiffReason.' + workspaceHistoryDisplay.fallbacks.unavailable);
}

function diffKindSymbol(kind) {
  if (kind === 'added') return '+';
  if (kind === 'removed') return '−';
  if (kind === 'type-changed') return '⇄';
  if (kind === 'unknown') return '?';
  return '~';
}

function DiffKindIcon({ kind }) {
  const Icon =
    kind === 'added'
      ? Plus
      : kind === 'removed'
        ? Minus
        : kind === 'unknown'
          ? TriangleAlert
          : RefreshCw;
  return <Icon size={panelDesignMetrics.iconSmall} strokeWidth={panelDesignMetrics.iconStrokeDense} aria-hidden="true" />;
}

function revisionBindingText(binding, currentRevision, tr) {
  if (binding === 'current') return tr('journalRevisionCurrent');
  if (binding === 'pinned-historical') return tr('journalRevisionPast');
  if (binding === 'retired') return tr('journalRevisionRetired');
  if (binding === 'orphan') return tr('journalRevisionOrphan');
  return currentRevision ? tr('journalRevisionUnknown') : tr('journalRevisionUnknown');
}

function relationBindingText(rel, tr) {
  if (rel.revisionBinding === 'current') return tr('journalRelationCurrentRev');
  if (rel.revisionBinding === 'pinned-historical') {
    return tr('journalRelationPinnedRev', { current: rel.currentRevision || '—' });
  }
  if (rel.revisionBinding === 'retired') return tr('journalRelationRetired');
  if (rel.revisionBinding === 'orphan') return tr('journalRelationOrphan');
  return tr('journalRelationUnknownRev');
}

function conflictCellText(cell, tr) {
  if (!cell) return '—';
  if (cell.isText) {
    return `${tr('journalTextLengthMeta')} (${cell.length ?? '—'})`;
  }
  return cell.text || '—';
}

function relationDirectionLabel(rel, tr) {
  if (rel.type === 'recovery-of' && (rel.direction === 'recovers' || rel.direction === 'recovered-by')) {
    return tr('journalRelation.recovery-of.' + rel.direction);
  }
  if (
    rel.type === 'declared-dependency' &&
    (rel.direction === 'predecessor' || rel.direction === 'successor')
  ) {
    return tr('journalRelation.declared-dependency.' + rel.direction);
  }
  return tr('journalRelationType.' + rel.type);
}

function OperationDetailPanel({
  detailState,
  tasks,
  tr,
  date,
  headingRef,
  onBack,
  onOpenRelated,
}) {
  const detail = detailState?.detail || null;
  const status = detailState?.status || 'loading';
  const taskKey = detail ? detail.task?.key || '' : detailState?.taskKey || '';
  const taskTitle = tasks.find((item) => item.key === taskKey)?.title || tr('removedTask');
  const relations = Array.isArray(detail?.relations) ? detail.relations : [];
  const inputRelations = relations.filter(
    (rel) =>
      rel.type === 'artifact-input' ||
      (rel.type === 'declared-dependency' && rel.direction === 'predecessor'),
  );
  const linkedRelations = relations.filter(
    (rel) => rel.type === 'recovery-of' || rel.type === 'declared-dependency',
  );
  const classificationKey =
    detail?.classification === 'recorded'
      ? 'journalRecorded'
      : detail?.classification === 'legacy'
        ? 'journalLegacy'
        : 'journalUnknown';

  return (
    <Section className="workspace-journal-detail" aria-live="polite">
      <div className="workspace-detail-header">
        <Action
          variant="quiet"
          icon={ArrowLeft}
          className="workspace-journal-back"
          onClick={onBack}
        >
          {tr('journalBack')}
        </Action>
        <h2 ref={headingRef} tabIndex={-1}>
          {tr('journalDetailTitle', { title: taskTitle })}
        </h2>
        <p className="workspace-boundary">{tr('journalDetailBoundary')}</p>
      </div>

      {status === 'loading' && (
        <Notice state="busy" title={tr('loading')} body={tr('journalDetailLoading')} />
      )}
      {status === 'scope-changed' && (
        <Notice
          state="error"
          title={tr('journalDetailError')}
          body={tr('journalDetailScopeChanged')}
        />
      )}
      {status === 'unavailable' && (
        <Notice
          state="ready"
          title={tr('journalDetailUnavailable')}
          body={
            KNOWN_UNAVAILABLE_REASONS.has(detailState?.reason)
              ? tr('journalUnavailableReason.' + detailState.reason)
              : tr('journalDetailErrorCode', { code: detailState?.reason || 'unavailable' })
          }
        />
      )}
      {status === 'error' && (
        <Notice
          state="error"
          title={tr('journalDetailError')}
          body={
            KNOWN_ERROR_REASONS.has(detailState?.reason)
              ? tr('journalErrorReason.' + detailState.reason)
              : tr('journalDetailErrorCode', { code: detailState?.reason || 'unknown' })
          }
        />
      )}

      {detail && status === 'ok' && (
        <>
          {detail.truncated && (
            <Notice
              state="ready"
              title={tr(
                detail.scopeNotice === 'read-only-truncated-256kib'
                  ? 'journalTruncated256KiB'
                  : 'journalDetailTruncated',
              )}
            />
          )}
          {detail.classification === 'legacy' && (
            <Notice state="ready" title={tr('journalLegacy')} body={tr('journalLegacyNotice')} />
          )}
          {detail.classification === 'unknown' && (
            <Notice state="error" title={tr('journalUnknown')} body={tr('journalUnknownNotice')} />
          )}
          {detail.failure && (
            <Notice
              state="error"
              title={tr('journalFailureTitle')}
              body={[
                KNOWN_FAILURE_CODES.has(detail.failure.code)
                  ? tr('journalFailureCode.' + detail.failure.code)
                  : tr('journalDetailErrorCode', { code: detail.failure.code || 'unknown' }),
                KNOWN_FAILURE_ACTIONS.has(detail.failure.action)
                  ? tr('journalFailureAction.' + detail.failure.action)
                  : '',
              ]
                .filter(Boolean)
                .join(' ')}
            />
          )}

          <dl className="workspace-detail-meta">
            <div>
              <dt>{tr('journalTaskKey')}</dt>
              <dd>
                <code>{detail.task?.key || '—'}</code>
              </dd>
            </div>
            <div>
              <dt>{tr('journalRevision')}</dt>
              <dd>
                <code className="workspace-detail-hash">{detail.task?.revision || '—'}</code>
                {detail.task?.revision && (
                  <span
                    className="workspace-detail-badge"
                    data-state={detail.task.revisionBinding === 'current' ? 'current' : 'stale'}
                  >
                    {revisionBindingText(detail.task.revisionBinding, detail.task.currentRevision, tr)}
                  </span>
                )}
              </dd>
            </div>
            <div>
              <dt>{tr('journalOperation')}</dt>
              <dd>
                <code>{detail.operationId || tr('journalUnknown')}</code>
                {detail.operation ? ` · ${detail.operation}` : ''}
                {detail.state ? ` · ${detail.state}` : ''}
              </dd>
            </div>
            <div>
              <dt>{tr('journalClassification')}</dt>
              <dd>
                {tr(classificationKey)} · {journalPhaseLabel(detail.phase, tr)}
              </dd>
            </div>
            <div>
              <dt>{tr('journalObservedScope')}</dt>
              <dd>
                {tr('journalScopeFile')}: <code>{detail.scope?.fileKey || '—'}</code> ·{' '}
                {tr('journalScopePage')}: <code>{detail.scope?.pageId || '—'}</code> ·{' '}
                {tr('journalScopeRuntime')}: <code>{detail.scope?.runtimeGeneration || '—'}</code>
              </dd>
            </div>
          </dl>

          <section className="workspace-detail-block" aria-labelledby="detail-inputs-heading">
            <h3 id="detail-inputs-heading">{tr('journalSectionInputs')}</h3>
            {!inputRelations.length ? (
              <p className="workspace-empty">{tr('journalInputsEmpty')}</p>
            ) : (
              <ul className="workspace-detail-list">
                {inputRelations.map((rel, idx) => (
                  <li
                    key={`rel-in-${rel.type}-${rel.taskKey || rel.artifact}-${idx}`}
                    data-state={rel.revisionBinding}
                    data-direction={rel.direction || undefined}
                  >
                    <span className="workspace-detail-rel-type">{relationDirectionLabel(rel, tr)}</span>{' '}
                    {rel.taskKey ? (
                      <>
                        <strong>{rel.title || rel.taskKey}</strong> (<code>{rel.taskKey}</code>)
                      </>
                    ) : (
                      <strong>{rel.artifact || '—'}</strong>
                    )}
                    {rel.revision && <code className="workspace-detail-hash">{rel.revision}</code>}
                    <span
                      className="workspace-detail-badge"
                      data-state={rel.revisionBinding === 'current' ? 'current' : rel.revisionBinding}
                    >
                      {relationBindingText(rel, tr)}
                    </span>
                    {rel.freshness && <span className="workspace-detail-sub">{rel.freshness}</span>}
                    {(rel.artifact || rel.artifactSha256) && (
                      <span className="workspace-detail-sub">
                        {rel.taskKey && rel.artifact ? rel.artifact : ''}
                        {rel.taskKey && rel.artifact && rel.artifactSha256 ? ' · ' : ''}
                        {rel.artifactSha256 || ''}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="workspace-detail-block" aria-labelledby="detail-diff-heading">
            <h3 id="detail-diff-heading">{tr('journalSectionDiff')}</h3>
            {detail.diff.status === 'unavailable' ? (
              <Notice
                state="ready"
                title={tr('journalDiffUnavailable')}
                body={diffReasonText(detail.diff.reason, tr)}
              />
            ) : !detail.diff.fields.length ? (
              <p className="workspace-empty">{tr('journalDiffUnchanged')}</p>
            ) : (
              <>
                {detail.diff.basis && (
                  <p className="workspace-detail-sub">
                    {tr('journalDiffBasis', { basis: detail.diff.basis, total: detail.diff.totalFields })}
                  </p>
                )}
                <div
                  className="workspace-diff-scroll"
                  tabIndex={0}
                  role="region"
                  aria-label={tr('journalDiffCaption')}
                >
                  <table className="workspace-diff-table">
                    <caption>{tr('journalDiffCaption')}</caption>
                    <thead>
                      <tr>
                        <th scope="col">{tr('journalDiffColKey')}</th>
                        <th scope="col">{tr('journalDiffColField')}</th>
                        <th scope="col">{tr('journalDiffColKind')}</th>
                        <th scope="col">{tr('journalDiffColBefore')}</th>
                        <th scope="col">{tr('journalDiffColAfter')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.diff.fields.map((row, idx) => (
                        <tr key={`${row.key}-${row.field}-${idx}`} data-kind={row.kind}>
                          <td data-label={tr('journalDiffColKey')}>
                            <code>{row.key || '—'}</code>
                          </td>
                          <td data-label={tr('journalDiffColField')}>
                            <code>{row.field || '—'}</code>
                          </td>
                          <td data-label={tr('journalDiffColKind')}>
                            <span className="workspace-diff-badge" data-kind={row.kind}>
                              <DiffKindIcon kind={row.kind} />
                              <span aria-hidden="true">{diffKindSymbol(row.kind)}</span>
                              <span>{tr('journalDiffKind.' + row.kind)}</span>
                            </span>
                          </td>
                          <td data-label={tr('journalDiffColBefore')}>
                            {row.isText
                              ? `${tr('journalTextLengthMeta')} (${row.textLengthBefore ?? '—'})`
                              : row.before || '—'}
                          </td>
                          <td data-label={tr('journalDiffColAfter')}>
                            {row.isText
                              ? `${tr('journalTextLengthMeta')} (${row.textLengthAfter ?? '—'})`
                              : row.after || '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {detail.diff.conflicts.length > 0 && (
              <div className="workspace-detail-conflicts">
                <h4>{tr('journalConflictTitle')}</h4>
                <ul className="workspace-detail-list">
                  {detail.diff.conflicts.map((conflict, idx) => (
                    <li key={`conflict-${conflict.key}-${idx}`}>
                      <strong>{conflict.key || '—'}</strong> · <code>{conflict.field || '—'}</code>
                      <span className="workspace-detail-sub">
                        {tr('journalConflictExpected')}: {conflictCellText(conflict.expectedBefore, tr)} ·{' '}
                        {tr('journalConflictPlannedAfter')}: {conflictCellText(conflict.plannedAfter, tr)} ·{' '}
                        {tr('journalConflictObserved')}: {conflictCellText(conflict.observed, tr)}
                      </span>
                      {conflict.scope && (
                        <span className="workspace-detail-sub">
                          {tr('journalConflictScope')}: {conflict.scope}
                        </span>
                      )}
                      {conflict.reasonCode && (
                        <span className="workspace-detail-sub">
                          {tr('journalConflictReason')}: {conflict.reasonCode}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          <section className="workspace-detail-block" aria-labelledby="detail-related-heading">
            <h3 id="detail-related-heading">{tr('journalSectionRelated')}</h3>
            <h4>{tr('journalPhasesTitle')}</h4>
            {!detail.phases.length ? (
              <p className="workspace-empty">{tr('journalPhasesEmpty')}</p>
            ) : (
              <ol className="workspace-detail-phases">
                {detail.phases.map((item, idx) => (
                  <li key={`${item.phase}-${idx}`}>
                    <span>{journalPhaseLabel(item.phase, tr)}</span>
                    {item.time && <time dateTime={item.time}> · {date(item.time)}</time>}
                  </li>
                ))}
              </ol>
            )}
            <h4>{tr('journalRecoveryLinksTitle')}</h4>
            {!linkedRelations.length ? (
              <p className="workspace-empty">{tr('journalNoRelated')}</p>
            ) : (
              <ul className="workspace-detail-list">
                {linkedRelations.map((rel, idx) => (
                  <li
                    key={`rec-${rel.direction || rel.type}-${rel.linkedOperationId || rel.taskKey}-${idx}`}
                    data-direction={rel.direction || undefined}
                  >
                    <span className="workspace-detail-rel-type">{relationDirectionLabel(rel, tr)}</span>{' '}
                    {rel.taskKey && <code>{rel.taskKey}</code>}
                    {rel.revision && <code className="workspace-detail-hash">{rel.revision}</code>}
                    {rel.linkedOperationId && rel.taskKey && rel.revision ? (
                      <button
                        type="button"
                        className="workspace-recovery-link"
                        aria-label={tr('journalRecoveryAria', {
                          label: relationDirectionLabel(rel, tr),
                          operationId: rel.linkedOperationId,
                        })}
                        onClick={() => onOpenRelated(rel)}
                      >
                        {tr('journalRecoveryOpen', { operationId: rel.linkedOperationId })}
                      </button>
                    ) : (
                      <span className="workspace-detail-sub">{tr('journalRecoveryNoOperationId')}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </Section>
  );
}

export default function Workspace({
  model: initialModel = {},
  locale = 'ko',
  t,
  send,
  setLocale,
  Shell,
}) {
  const [model, setModel] = useState(initialModel);
  const [ready, setReady] = useState(Boolean(initialModel.tasks));
  const [view, setView] = useState(initialModel.view || 'tasks');
  const [project, setProject] = useState(initialModel.project || '');
  const [stage, setStage] = useState('');
  const [activityTask, setActivityTask] = useState('');
  const [control, setControl] = useState(null);
  const [carouselNotice, setCarouselNotice] = useState(null);
  const [carouselLink, setCarouselLink] = useState(null);
  const [focusTask, setFocusTask] = useState(null);
  const [dependencyKey, setDependencyKey] = useState('');
  const [detailView, setDetailView] = useState(null);
  const [profilePanelOpen, setProfilePanelOpen] = useState(false);
  const [profileRefreshing, setProfileRefreshing] = useState(false);
  const session = useRef(null);
  const modelRef = useRef(initialModel);
  const sendRef = useRef(send);
  const localeRef = useRef(setLocale);
  const focusTargets = useRef(new Map());
  const detailTriggerRefs = useRef(new Map());
  const detailHeadingRef = useRef(null);
  const detailViewRef = useRef(null);
  const pendingDetailRef = useRef(null);
  const detailRequestSeq = useRef(0);
  const detailRestoreRef = useRef(null);
  const detailBackStackRef = useRef([]);
  const pendingRestoreRef = useRef(null);
  const focusDetailHeadingRef = useRef(false);
  const heading = useRef(null);
  useEffect(() => {
    sendRef.current = send;
    localeRef.current = setLocale;
  }, [send, setLocale]);
  useEffect(() => {
    modelRef.current = model;
  }, [model]);
  useEffect(() => {
    detailViewRef.current = detailView;
  }, [detailView]);
  const tr = (key, params) => t('workspace.' + key, params);
  const sendMessage = (type, extra = {}) =>
    sendRef.current({ type, workspaceSession: session.current, ...extra });

  const refreshProfileContext = () => {
    if (profileRefreshing || busy) return;
    setProfileRefreshing(true);
    sendRef.current({ type: 'workspace-home-ready', locale });
  };

  useEffect(() => {
    function receive(event) {
      const message = event.data?.pluginMessage;
      if (!message) return;
      if (['workspace-carousel-selected','workspace-carousel-presented','workspace-carousel-error'].includes(message.type)) {
        if (message.workspaceSession && message.workspaceSession !== session.current) return;
        setCarouselNotice(message.type === 'workspace-carousel-selected' ? 'selected' :
          message.type === 'workspace-carousel-presented' ? 'presented' : message.message || 'error');
        setCarouselLink(verifiedPresentationLink(message, {fileKey:modelRef.current.fileKey,
          tasks:tasksOf(modelRef.current), history:historyOf(modelRef.current)}));
        return;
      }
      if (message.type === DETAIL_PROTOCOL.resultType) {
        const currentScope = buildDetailScope(modelRef.current, session.current);
        if (isDetailResponseStale(pendingDetailRef.current, message, currentScope)) return;
        const expectedTaskKey = pendingDetailRef.current?.taskKey || '';
        pendingDetailRef.current = null;
        const result = normalizeDetailResult(
          message,
          currentScope,
          tasksOf(modelRef.current),
          modelRef.current.retired,
        );
        if (result.status === 'scope-changed') {
          detailBackStackRef.current = [];
        }
        setDetailView({
          ...result,
          taskKey: result.detail?.task?.key || expectedTaskKey,
        });
        return;
      }
      if (message.type === DETAIL_PROTOCOL.scopeChangedType) {
        if (!session.current || message.workspaceSession !== session.current) return;
        setProfileRefreshing(false);
        const nextModelPatch = {
          fileKey: typeof message.fileKey === 'string' && message.fileKey ? message.fileKey : null,
          pageId: typeof message.pageId === 'string' && message.pageId ? message.pageId : null,
          ...(message.profile ? { profile: message.profile } : { profile: null }),
          profileUnavailable: message.profileUnavailable === true,
          ...(Array.isArray(message.tasks) ? { tasks: message.tasks } : {}),
          ...(Array.isArray(message.journalHistory) ? { journalHistory: message.journalHistory } : {}),
          ...(typeof message.journalUnavailable === 'boolean'
            ? { journalUnavailable: message.journalUnavailable }
            : {}),
          ...(Array.isArray(message.inputFreshness) ? { inputFreshness: message.inputFreshness } : {}),
        };
        const nextModel = { ...modelRef.current, ...nextModelPatch };
        const nextScope = buildDetailScope(nextModel, session.current);
        modelRef.current = nextModel;
        setModel(nextModel);
        setProfilePanelOpen(false);
        pendingDetailRef.current = null;
        detailBackStackRef.current = [];
        if (detailViewRef.current) {
          focusDetailHeadingRef.current = true;
          setDetailView({
            status: 'scope-changed',
            reason: 'scope-changed',
            operationId: null,
            detail: null,
            scope: nextScope,
          });
        }
        return;
      }
      if (message.type === 'workspace-control-state') {
        if (message.workspaceSession !== session.current) return;
        const nextModelPatch = {
          ...(Array.isArray(message.history) ? { history: message.history } : {}),
          ...(Array.isArray(message.journalHistory)
            ? { journalHistory: message.journalHistory, journalUnavailable: message.journalUnavailable === true }
            : message.journalUnavailable === true
              ? { journalUnavailable: true }
              : {}),
          ...(Array.isArray(message.inputFreshness) ? { inputFreshness: message.inputFreshness } : {}),
          ...(typeof message.fileKey === 'string' ? { fileKey: message.fileKey } : {}),
          ...(typeof message.pageId === 'string' ? { pageId: message.pageId } : {}),
          ...(message.runtime !== undefined ? { runtime: message.runtime } : {}),
          ...(typeof message.runtimeGeneration === 'string'
            ? { runtimeGeneration: message.runtimeGeneration }
            : {}),
        };
        const nextScope = buildDetailScope({ ...modelRef.current, ...nextModelPatch }, session.current);
        setControl({ busy: message.busy === true, outcome: message.outcome });
        if (Object.keys(nextModelPatch).length) {
          setModel((previous) => ({ ...previous, ...nextModelPatch }));
        }
        if (detailViewRef.current && !scopesMatch(detailViewRef.current.scope, nextScope)) {
          pendingDetailRef.current = null;
          detailBackStackRef.current = [];
          focusDetailHeadingRef.current = true;
          setDetailView({
            status: 'scope-changed',
            reason: 'scope-changed',
            operationId: null,
            detail: null,
            scope: nextScope,
          });
        } else if (message.journalUnavailable === true && detailViewRef.current?.status === 'loading') {
          pendingDetailRef.current = null;
          setDetailView({
            status: 'unavailable',
            reason: 'control-unavailable',
            operationId: detailViewRef.current.operationId || null,
            taskKey: detailViewRef.current.taskKey || '',
            detail: null,
            scope: nextScope,
          });
        }
      } else if (message.type === 'workspace-profile-denied') {
        if (message.workspaceSession && message.workspaceSession !== session.current) return;
        setModel((previous) => ({ ...previous, deniedOperation: message.operation || 'unknown' }));
      } else if (message.type === 'workspace-error') {
        if (session.current && message.workspaceSession !== session.current) return;
        setProfileRefreshing(false);
        setModel((previous) => ({ ...previous, error: message.message, errorCode: message.code }));
      } else if (message.type === 'workspace-tasks') {
        const previousModel = modelRef.current;
        const changedProfileScope = (session.current && message.workspaceSession !== session.current) ||
          previousModel.fileKey !== message.fileKey || previousModel.pageId !== message.pageId ||
          previousModel.profile?.context?.userId !== message.profile?.context?.userId;
        setProfileRefreshing(false);
        if (changedProfileScope) setProfilePanelOpen(false);
        if (message.workspaceSession !== session.current) setCarouselLink(null);
        session.current = message.workspaceSession;
        const nextScope = buildDetailScope(message, message.workspaceSession);
        if (detailViewRef.current) {
          if ((message.view && message.view !== 'history') || !scopesMatch(detailViewRef.current.scope, nextScope)) {
            pendingDetailRef.current = null;
            detailBackStackRef.current = [];
            if (message.view && message.view !== 'history') {
              detailRestoreRef.current = null;
              setDetailView(null);
            } else {
              focusDetailHeadingRef.current = true;
              setDetailView({
                status: 'scope-changed',
                reason: 'scope-changed',
                operationId: null,
                detail: null,
                scope: nextScope,
              });
            }
          }
        }
        const tasks = tasksOf(message);
        const previous = [...historyOf(message)]
          .reverse()
          .map((event) => tasks.find((task) => task.key === event.taskKey))
          .find(Boolean);
        setReady(true);
        setModel(message);
        modelRef.current = message;
        setView(message.view || 'tasks');
        setProject(
          message.project ||
            previous?.project ||
            tasks.find((task) => !task.fileKey || task.fileKey === message.fileKey)?.project ||
            tasks[0]?.project ||
            '',
        );
        setStage('');
        setActivityTask(message.focusKey || '');
        setFocusTask(message.focusKey || null);
        if (locales.has(message.locale)) localeRef.current?.(message.locale);
      }
    }
    window.addEventListener('message', receive);
    sendRef.current({ type: 'workspace-home-ready', locale: window.FlowUI?.locale });
    const heartbeat = window.setInterval(() => {
      if (session.current)
        sendRef.current({
          type: 'workspace-control-tick',
          workspaceSession: session.current,
          fileKey: modelRef.current.fileKey,
        });
    }, 1000);
    return () => {
      window.removeEventListener('message', receive);
      window.clearInterval(heartbeat);
    };
  }, []);

  const tasks = tasksOf(model);
  const history = historyOf(model);
  const projects = [...new Set(tasks.map((task) => task.project).filter(Boolean))];
  const projectTasks = tasks.filter((task) => !project || task.project === project);
  const profileTasks = projectTasks.filter((task) => task.profileCanOpen !== false);
  const profileHiddenTaskCount = projectTasks.length - profileTasks.length;
  const inputFreshness = task => (Array.isArray(model.inputFreshness) ? model.inputFreshness : []).find(row => row.taskKey === task.key && row.revision === task.revision);
  const activityHistory = history.filter(event => !project || tasks.find(task => task.key === event.taskKey)?.project === project);
  const activity = workspaceActivity(projectTasks, activityHistory);
  const scoped = profileTasks.filter((task) => !stage || task.kind === stage);
  const recommendation = view === 'tasks' && !model.profile?.needsSetup && !model.profileUnavailable
    ? selectRecommendation(model, scoped) : null;
  const recommended = recommendation?.task;
  const recommendedEvent = recommended ? latestFor(model, recommended) : null;
  const carouselTasks = profileTasks.filter(task => task.kind === 'native-edit' && task.fileKey === model.fileKey && task.pageId)
    .map(task => {
      const event = [...history].reverse().find(item => item.taskKey === task.key && item.revision === task.revision
        && item.carousel?.schema === 'figma-flow-carousel-summary-v1' && item.carousel.file_key === model.fileKey
        && item.carousel.page_id === task.pageId);
      return {task, event, carousel:event?.carousel || null};
    });
  const carouselRequest = type => (event, carousel) => {
    setCarouselNotice(null);
    setCarouselLink(null);
    sendMessage(type, {taskKey:event.taskKey, revision:event.revision, executionId:event.executionId,
      stateId:carousel.initial_state, nodeId:carousel.flow_start_node_id});
  };
  const carouselActions = {presentLink:carouselLink, onSelectCarousel:carouselRequest('workspace-carousel-select'),
    onPresentCarousel:carouselRequest('workspace-carousel-present')};
  const busy = control?.busy === true;
  const hasError = Boolean(model.error || model.errorCode);
  const noticeCode = ['wrong-file', 'chat-not-paired', 'profile-required', 'example-unavailable'].includes(model.errorCode)
    ? model.errorCode : 'open-failed';
  const recent = [...history]
    .reverse()
    .find(
      (event) =>
        projectTasks.some((task) => task.key === event.taskKey && task.revision === event.revision) &&
        event.status !== 'requested',
    );
  const previewSource = workspacePreviews(recommended).length
    ? recommended
    : projectTasks.find(
        (task) => task.project === recommended?.project && workspacePreviews(task).length,
      );
  const remaining = scoped.filter((task) => (view === 'codex' ? task.threadId : task !== recommended));
  const visibleHistory = history
    .map((event, index) => ({
      ...event,
      eventKey: [event.taskKey, event.revision, event.time, event.operation, event.status, index].join(
        ':',
      ),
    }))
    .reverse()
    .filter(
      (event) => (!project || tasks.find((task) => task.key === event.taskKey)?.project === project) &&
        (!activityTask || event.taskKey === activityTask),
    );
  const stateText = (event) => tr(event.operation === 'download' ? 'downloadRequested' : event.status);
  const date = (time) => new Date(time).toLocaleString(locale);
  const rememberFocus = (key) => (node) => {
    if (node) focusTargets.current.set(key, node);
    else focusTargets.current.delete(key);
  };
  const rememberDetailTrigger = (key) => (node) => {
    if (node) detailTriggerRefs.current.set(key, node);
    else detailTriggerRefs.current.delete(key);
  };
  useEffect(() => {
    if (!focusTask || busy) return;
    const target = focusTargets.current.get(focusTask) || heading.current;
    target?.focus();
    setFocusTask(null);
  }, [focusTask, view, busy, model]);
  useEffect(() => {
    if (detailView && focusDetailHeadingRef.current) {
      focusDetailHeadingRef.current = false;
      detailHeadingRef.current?.focus();
    }
  }, [detailView]);
  useEffect(() => {
    if (detailView || view !== 'history' || !pendingRestoreRef.current) return;
    const saved = pendingRestoreRef.current;
    pendingRestoreRef.current = null;
    if (typeof window !== 'undefined') {
      if (typeof window.scrollTo === 'function') window.scrollTo(0, saved.scrollY || 0);
      if (typeof document !== 'undefined' && document.documentElement) {
        document.documentElement.scrollTop = saved.scrollY || 0;
      }
    }
    const trigger = detailTriggerRefs.current.get(saved.triggerKey);
    (trigger || heading.current)?.focus?.();
  }, [detailView, view, project, activityTask]);
  const closeOperationDetail = () => {
    pendingDetailRef.current = null;
    if (detailViewRef.current?.status !== 'scope-changed' && detailBackStackRef.current.length > 0) {
      const previous = detailBackStackRef.current.pop();
      focusDetailHeadingRef.current = true;
      setDetailView(previous);
      return;
    }
    detailBackStackRef.current = [];
    if (detailRestoreRef.current) {
      pendingRestoreRef.current = detailRestoreRef.current;
      setProject(detailRestoreRef.current.project);
      setActivityTask(detailRestoreRef.current.activityTask);
      detailRestoreRef.current = null;
    }
    setDetailView(null);
  };
  useEffect(() => {
    if (!detailView || view !== 'history' || typeof window === 'undefined' || typeof window.addEventListener !== 'function') {
      return;
    }
    const onKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        closeOperationDetail();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [detailView, view]);
  const openOperationDetail = (row, triggerKey, { pushHistory = false } = {}) => {
    const currentScope = buildDetailScope(modelRef.current, session.current);
    const scrollY =
      typeof window !== 'undefined' && typeof window.scrollY === 'number'
        ? window.scrollY
        : typeof document !== 'undefined' && document.documentElement
          ? document.documentElement.scrollTop || 0
          : 0;
    if (pushHistory && detailViewRef.current) {
      detailBackStackRef.current = [...detailBackStackRef.current, detailViewRef.current];
    } else {
      detailBackStackRef.current = [];
      detailRestoreRef.current = {
        triggerKey: triggerKey || row?.operationId || '',
        project,
        activityTask,
        scrollY,
      };
    }
    focusDetailHeadingRef.current = true;
    const opId = safeOperationId(row?.operationId);
    const taskKey = typeof row?.taskKey === 'string' ? row.taskKey.trim() : '';
    const revision =
      typeof row?.revision === 'string' && /^[a-f0-9]{64}$/i.test(row.revision.trim())
        ? row.revision.trim().toLowerCase()
        : '';
    if (!opId) {
      pendingDetailRef.current = null;
      const fallbackDetail = normalizeDetailDto(
        {
          schema: OPERATION_DETAIL_SCHEMA,
          classification: row?.classification === 'legacy' ? 'legacy' : 'unknown',
          operation: row?.operation || '',
          task: taskKey ? { key: taskKey, revision } : null,
        },
        currentScope,
        tasks,
        model.retired,
      );
      setDetailView({
        status: 'ok',
        reason: null,
        operationId: null,
        taskKey: fallbackDetail.task.key,
        revision: fallbackDetail.task.revision,
        detail: fallbackDetail,
        scope: currentScope,
      });
      return;
    }
    if (!taskKey || taskKey.length > 200 || !revision) {
      pendingDetailRef.current = null;
      setDetailView({
        status: 'error',
        reason: 'invalid-task-revision-binding',
        operationId: opId,
        taskKey,
        revision,
        detail: null,
        scope: currentScope,
      });
      return;
    }
    const requestId = 'detail-' + ++detailRequestSeq.current;
    pendingDetailRef.current = {
      requestId,
      operationId: opId,
      taskKey,
      revision,
      scope: currentScope,
    };
    setDetailView({
      status: 'loading',
      requestId,
      operationId: opId,
      taskKey,
      revision,
      detail: null,
      scope: currentScope,
    });
    sendMessage(DETAIL_PROTOCOL.requestType, {
      operationId: opId,
      taskKey,
      revision,
      requestId,
    });
  };
  const openTask = (task, chat = false) => {
    if (!task || task.profileCanOpen === false) return;
    return sendMessage(chat ? 'workspace-chat-open' : 'workspace-open', { key: task.key });
  };
  const navigate = (name) => {
    pendingDetailRef.current = null;
    detailBackStackRef.current = [];
    detailRestoreRef.current = null;
    pendingRestoreRef.current = null;
    setDetailView(null);
    setView(name);
    setStage('');
    setActivityTask('');
  };
  const changeLocale = (code) => {
    if (locales.has(code)) sendMessage('workspace-locale', { locale: code });
  };
  const jumpToReceipt = (task) => {
    pendingDetailRef.current = null;
    detailBackStackRef.current = [];
    detailRestoreRef.current = null;
    pendingRestoreRef.current = null;
    setDetailView(null);
    setView('history');
    setStage('');
    setActivityTask(task.key);
    setFocusTask(task.key);
  };
  const rowKey = (event, index) => event.eventKey || String(index);

  return (
    <Shell view="workspace" active={view} busy={busy} onNavigate={navigate} onLocale={changeLocale}>
      <header className="workspace-context">
        <div>
          <h1 ref={heading} tabIndex={-1}>
            {project ||
              (projects.length === 1 ? projects[0] : tr(projects.length ? 'allProjects' : 'title'))}
          </h1>
          <p>
            {tr('currentFile')} · {tr('taskCount', { count: projectTasks.length })}
          </p>
        </div>
        {view === 'tasks' && model.controlEnabled && <Action variant="quiet" icon={RefreshCw} disabled={busy} onClick={() => sendRef.current({type:'workspace-home-ready',locale})}>{tr('refreshInputs')}</Action>}
        {model.profile && !profilePanelOpen && (
          <Action variant="quiet" icon={UserRound} disabled={profileRefreshing || busy}
            aria-label={tr('profile.settingsButton')} onClick={() => setProfilePanelOpen(true)}>
            {tr('profile.settingsButton')}
          </Action>
        )}
        {projects.length > 1 && (
          <label className="workspace-project">
            <span aria-hidden="true">{tr('switchProject')}</span>
            <select
              aria-label={tr('project')}
              value={project}
              onChange={(event) => {
                pendingDetailRef.current = null;
                detailBackStackRef.current = [];
                detailRestoreRef.current = null;
                pendingRestoreRef.current = null;
                setDetailView(null);
                setProject(event.target.value);
                setStage('');
                setActivityTask('');
              }}
            >
              <option value="">{tr('allProjects')}</option>
              {projects.map((name) => (
                <option value={name} key={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
      </header>
      {model.controlEnabled && <p className="workspace-auto">{t('common.modeAutomatic')}</p>}
      {!profilePanelOpen && view === 'tasks' && <WorkspaceHandoffHelp capabilities={model.profile?.capabilities} tr={tr} />}
      {model.profileUnavailable === true && (
        <Notice state="error" title={tr('profile.loadErrorTitle')} body={tr('profile.loadErrorBody')}>
          <Action variant="quiet" icon={RefreshCw} disabled={busy || profileRefreshing}
            onClick={refreshProfileContext}>
            {tr('profile.retry')}
          </Action>
        </Notice>
      )}
      {model.deniedOperation && (
        <Notice state="error" title={tr('profile.operationDeniedTitle')}
          body={tr('profile.operationDeniedBody', { operation: model.deniedOperation })} />
      )}
      {profilePanelOpen && model.profile && (
        <WorkspaceProfile
          key={[session.current, model.profile.context?.fileKey, model.profile.context?.pageId].join(':')}
          profile={model.profile} tr={tr} onRefresh={refreshProfileContext} onClose={() => setProfilePanelOpen(false)}
          busy={busy} refreshing={profileRefreshing}
        />
      )}
      {(!ready || !tasks.length || hasError || model.storageError) && (
        <Notice
          state={!ready ? 'busy' : hasError ? 'error' : 'ready'}
          title={tr(
            !ready ? 'loading' : hasError ? 'error' : model.storageError ? 'nav.history' : 'empty',
          )}
          body={tr(!ready ? 'loadingBody' : hasError
            ? 'notice.' + noticeCode
            : model.storageError ? 'storageError' : 'emptyBody')}
        />
      )}
      {model.error && (
        <Disclosure title={tr('notice.technical')}>
          <pre className="panel-code">{model.error}</pre>
        </Disclosure>
      )}
      {control && (busy || control.outcome !== 'finished' || !recent) && (
        <Notice
          state={busy ? 'busy' : ['failed', 'uncertain'].includes(control.outcome) ? 'error' : 'success'}
          title={tr(busy ? 'controlBusy' : 'controlDone')}
          body={tr(
            'control.' +
              (['finished', 'failed', 'uncertain'].includes(control.outcome)
                ? control.outcome
                : 'waiting'),
          )}
        />
      )}
      {recent && view !== 'history' && !recommendation?.inspect && (
        <div className="workspace-receipt" role="status">
          <EventIcon status={recent.status} />
          <span>
            {tasks.find((task) => task.key === recent.taskKey)?.title} · {stateText(recent)}
          </span>
          <time dateTime={recent.time}>
            {new Date(recent.time).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' })}
          </time>
        </div>
      )}
      {view === 'tasks' && profileHiddenTaskCount > 0 && (
        <p className="workspace-profile-hidden-tasks" role="status">
          {tr('profile.hiddenTasks', { count: profileHiddenTaskCount })}
        </p>
      )}
      {view === 'tasks' &&
        profileTasks.length > 4 &&
        new Set(profileTasks.map((task) => task.kind)).size > 1 && (
          <label className="workspace-filter">
            {tr('typeFilter')}
            <select value={stage} disabled={busy} onChange={(event) => setStage(event.target.value)}>
              <option value="">{tr('allStages')}</option>
              {[...new Set(profileTasks.map((task) => task.kind))].map((kind) => (
                <option key={kind} value={kind}>
                  {tr('kind.' + kind)}
                </option>
              ))}
            </select>
          </label>
        )}
      {(view === 'tasks' || (view === 'history' && !detailView)) && ready && projectTasks.length > 0 && (
        <ActivitySummary activity={activity} tr={tr} />
      )}
      {view === 'tasks' && ready && carouselTasks.length > 0 && <CarouselOverview items={carouselTasks.slice(0,16)} tr={tr}
        notice={carouselNotice}
        onOpenTask={openTask} {...carouselActions}
      />}
      {recommended && (
        <>
          <PreviewStrip items={workspacePreviews(previewSource)} />
          <Section className="workspace-next">
            <p className="eyebrow">{tr(recommendation.inspect ? 'latestResult' : 'next')}</p>
            <div className="workspace-next-line">
              <h2>{recommended.title}</h2>
              <Action
                variant="primary"
                disabled={busy}
                ref={rememberFocus(recommended.key)}
                aria-label={tr(
                  recommendation.inspect
                    ? 'receiptFor'
                    : model.controlEnabled && recommended.threadId
                      ? 'chatOpen'
                      : 'openTask',
                  { title: recommended.title },
                )}
                onClick={() =>
                  recommendation.inspect
                    ? jumpToReceipt(recommended)
                    : openTask(recommended, !!(model.controlEnabled && recommended.threadId))
                }
              >
                {recommendation.inspect
                  ? tr('viewReceipt')
                  : model.controlEnabled && recommended.threadId
                    ? t('common.continueCodex')
                    : tr('open')}
              </Action>
            </div>
            <p>
              {tr('kind.' + recommended.kind)} ·{' '}
              {recommendation.inspect && recommendedEvent
                ? stateText(recommendedEvent) + ' · ' + date(recommendedEvent.time)
                : tr(
                    !recommendedEvent
                      ? 'nextNew'
                      : recommendedEvent.status === 'failed'
                        ? 'nextRetry'
                        : 'nextCheck',
                  )}
            </p>
            <button type="button" className="workspace-dependency-link" onClick={() => setDependencyKey(dependencyKey === recommended.key ? '' : recommended.key)} aria-expanded={dependencyKey === recommended.key}>{tr('dependencyHeading')}</button>
            {(recommended.has_input_record || Array.isArray(recommended.input_summary)) && <AssetDisclosure summary={recommended.input_summary} freshness={inputFreshness(recommended)} tr={tr} />}
          </Section>
        </>
      )}
      {view === 'history' ? (
        detailView ? (
          <OperationDetailPanel
            detailState={detailView}
            tasks={tasks}
            tr={tr}
            date={date}
            headingRef={detailHeadingRef}
            onBack={closeOperationDetail}
            onOpenRelated={(rel) =>
              openOperationDetail(
                { operationId: rel.linkedOperationId, taskKey: rel.taskKey, revision: rel.revision },
                null,
                { pushHistory: true },
              )
            }
          />
        ) : (
        <>
        <Section title={tr('journalTitle')}>
          <p className="workspace-boundary">{tr('journalBoundary')}</p>
          {model.journalUnavailable && <p role="status">{tr('journalUnavailable')}</p>}
          {!model.journalUnavailable && !(model.journalHistory || []).length && <p>{tr('journalEmpty')}</p>}
          <ol className="workspace-history">
            {(Array.isArray(model.journalHistory) ? model.journalHistory : []).filter(row =>
              (!project || tasks.find(task => task.key === row.taskKey)?.project === project) && (!activityTask || row.taskKey === activityTask))
              .slice(-80).reverse().map((row, index) => {
                const triggerKey = row.operationId || `${row.taskKey || 'unknown'}:${index}`;
                const taskTitle = tasks.find(task => task.key === row.taskKey)?.title || tr('removedTask');
                return (
                <li key={triggerKey} className="workspace-journal-row">
                  <div className="workspace-journal-row-head">
                    <h3>{taskTitle}</h3>
                    <button
                      type="button"
                      className="workspace-journal-detail-btn"
                      ref={rememberDetailTrigger(triggerKey)}
                      aria-label={tr('journalDetailFor', { title: taskTitle, operationId: row.operationId || tr('journalUnknown') })}
                      onClick={() => openOperationDetail(row, triggerKey)}
                    >
                      {tr('journalViewDetail')}
                    </button>
                  </div>
                  <p>{tr('journalOperation')} · <code>{row.operationId || tr('journalUnknown')}</code>{row.revision ? <> · <code className="workspace-detail-hash">{row.revision}</code></> : null}</p>
                  <p>{tr(row.classification === 'recorded' ? 'journalRecorded' : row.classification === 'legacy' ? 'journalLegacy' : 'journalUnknown')} · {journalPhaseLabel(row.phase, tr)}</p>
                  <ol>{(Array.isArray(row.phases) ? row.phases : []).map((event, phaseIndex) => <li key={phaseIndex}>
                    <span>{journalPhaseLabel(event.phase, tr)}</span> · <time dateTime={event.time}>{date(event.time)}</time>
                  </li>)}</ol>
                </li>
                );
              })}
          </ol>
        </Section>
        <Section title={tr('historyTitle')}>
          <p className="workspace-activity-caption">{tr('flowBoundary')}</p>
          <label className="workspace-filter">
            {tr('flowFilter')}
            <select value={activityTask} onChange={event => setActivityTask(event.target.value)}>
              <option value="">{tr('allTasks')}</option>
              {projectTasks.map(task => <option value={task.key} key={task.key}>{task.title}</option>)}
            </select>
          </label>
          {!visibleHistory.length && <p className="workspace-empty">{tr('historyEmpty')}</p>}
          <ExecutionFlows
            flows={activity.flows.filter(flow => profileTasks.some(task => task.key === flow.steps[0].event.taskKey)
              && (!activityTask || flow.steps[0].event.taskKey === activityTask))}
            tasks={profileTasks} tr={tr} stateText={stateText} date={date} rememberFocus={rememberFocus}
            carouselNotice={carouselNotice} {...carouselActions}
            fileKey={model.fileKey}
          />
          {!!activity.legacy.filter(step => !activityTask || step.event.taskKey === activityTask).length && <details className="workspace-flow workspace-unlinked">
            <summary ref={activityTask && !activity.flows.some(flow => flow.steps[0].event.taskKey === activityTask) ? rememberFocus(activityTask) : undefined}><span>{tr('unlinkedHistory')}</span><span>{tr('flowSteps', { count: activity.legacy.filter(step => !activityTask || step.event.taskKey === activityTask).length })}</span></summary>
            <ol>{activity.legacy.filter(step => !activityTask || step.event.taskKey === activityTask).map(({ event, index, current }) => <li key={index} data-state={event.status}>
              <span>{tasks.find(task => task.key === event.taskKey)?.title || tr('removedTask')} · {event.operation === 'download' ? tr('downloadRequested') : tr('op.' + event.operation)} · {stateText(event)}</span>
              <time dateTime={event.time}>{date(event.time)}</time>
              <span>{current ? tr('currentRevision') : tr('stale')}</span>
            </li>)}</ol>
          </details>}
          {!!visibleHistory.length && <details className="workspace-raw-history"><summary>{tr('rawHistory')}</summary>
          <ol className="workspace-history">
            {visibleHistory.map((event, index) => {
              const task = tasks.find((task) => task.key === event.taskKey),
                stale = !task || task.revision !== event.revision;
              const operation = tr(
                event.operation === 'verification'
                  ? 'verification'
                  : event.operation === 'download'
                    ? 'downloadRequested'
                    : 'op.' + event.operation,
              );
              return (
                <li key={rowKey(event, index)} data-state={event.status}>
                  <EventIcon status={event.status} />
                  <div className="workspace-history-meta">
                    <time dateTime={event.time}>{date(event.time)}</time>
                    {stale && <span>{tr('stale')}</span>}
                  </div>
                  <h3>{task?.title || tr('removedTask')}</h3>
                  <p>
                    {event.operation === 'download' ? operation : operation + ' · ' + stateText(event)}
                  </p>
                  {task && task.profileCanOpen !== false && (
                    <Action
                      variant="quiet"
                                            disabled={busy || (!!task.fileKey && task.fileKey !== model.fileKey)}
                      onClick={() => openTask(task)}
                    >
                      {tr(stale ? 'openCurrent' : 'open')}
                    </Action>
                  )}
                </li>
              );
            })}
          </ol>
          </details>}
          <p className="workspace-boundary">{tr('historyBoundary')}</p>
        </Section>
        </>
        )
      ) : (
        <Section>
          {view === 'tasks' && dependencyKey && profileTasks.some((task) => task.key === dependencyKey) && (
            <DependencyText tasks={profileTasks} selected={dependencyKey} retired={model.retired} onSelect={setDependencyKey} tr={tr} />
          )}
          {!!remaining.length && view === 'tasks' && (
            <h2 className="workspace-list-title">{tr(recommended ? 'otherTasks' : 'allStages')}</h2>
          )}
          {remaining.map((task) => {
            const event = latestFor(model, task),
              wrong = !!task.fileKey && task.fileKey !== model.fileKey;
            const Icon =
              task.kind === 'sync' ? RefreshCw : task.kind === 'discover' ? ScanSearch : FileText;
            return (
              <div className="workspace-row-group" key={task.key}>
              <Action
                className="workspace-row"
                variant="quiet"
                ref={rememberFocus(task.key)}
                disabled={busy || wrong}
                aria-label={tr(view === 'codex' ? 'chatOpen' : wrong ? 'wrongOpen' : 'openTask', {
                  title: task.title,
                })}
                onClick={() => openTask(task, view === 'codex')}
              >
                <Icon size={panelDesignMetrics.iconLarge} strokeWidth={panelDesignMetrics.iconStrokeStandard} aria-hidden="true" />
                <span className="workspace-row-info">
                  <span className="workspace-row-title">{task.title}</span>
                  <span
                    className="workspace-row-meta"
                    title={[task.fileKey, task.pageId].filter(Boolean).join(' / ')}
                  >
                    {tr('kind.' + task.kind)} · {tr(wrong ? 'wrongFile' : 'currentFile')}
                    {task.pageId ? ' · ' + tr('page') : ''}
                  </span>
                  <span className="workspace-row-state" data-state={event?.status || 'ready'}>
                    {event ? stateText(event) + ' · ' + tr('op.' + event.operation) : tr('notRun')}
                  </span>
                </span>
                <ArrowRight size={panelDesignMetrics.iconStandard} strokeWidth={panelDesignMetrics.iconStrokeStandard} aria-hidden="true" />
              </Action>
              <button type="button" className="workspace-history-link" onClick={() => jumpToReceipt(task)}>{tr('viewTaskFlow')}</button>
              <button type="button" className="workspace-dependency-link" onClick={() => setDependencyKey(task.key)}>{tr('dependencyHeading')}</button>
              {(task.has_input_record || Array.isArray(task.input_summary)) && <AssetDisclosure summary={task.input_summary} freshness={inputFreshness(task)} tr={tr} />}
              </div>
            );
          })}
          {!remaining.length && !recommended && tasks.length > 0 && (
            <p className="workspace-empty">{tr(profileHiddenTaskCount > 0 ? 'profile.noVisibleTasks' : view === 'codex' ? 'noChat' : 'noMatch')}</p>
          )}
        </Section>
      )}
    </Shell>
  );
}
