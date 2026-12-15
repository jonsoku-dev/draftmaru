import React from 'react';
import { RefreshCw } from 'lucide-react';
import { Action, Section } from './components.jsx';

const shown = (value, fallback) => (typeof value === 'string' && value.trim() ? value : fallback);

export function WorkspaceHandoffHelp({ capabilities, tr }) {
  if (!capabilities?.devHandoff) return null;
  return (
    <details className="workspace-profile-handoff">
      <summary>{tr('profile.devHandoffTitle')}</summary>
      <p>{tr(capabilities.devInspect ? 'profile.devHandoffInspect' : 'profile.devHandoffDesign')}</p>
      <p>{tr('profile.devHandoffBoundary')}</p>
    </details>
  );
}

export default function WorkspaceProfile({ profile, tr, onRefresh, onClose, busy = false, refreshing = false }) {
  const context = profile?.context || {};
  const capabilities = profile?.capabilities || {};
  const workflow = capabilities.designEdit ? 'edit' : capabilities.designRead ? 'read' : 'none';
  const disabled = busy || refreshing;
  const details = [
    ['userId', 'profile.context.userId'],
    ['fileKey', 'profile.context.fileKey'],
    ['pageId', 'profile.context.pageId'],
    ['apiVersion', 'profile.context.apiVersion'],
    ['pluginVersion', 'profile.context.pluginVersion'],
    ['pluginId', 'profile.context.pluginId'],
    ['locale', 'profile.context.locale'],
  ];
  const rows = [
    ['userName', 'profile.context.userName'],
    ['fileName', 'profile.context.fileName'],
    ['pageName', 'profile.context.pageName'],
  ];

  return (
    <Section
      className="workspace-profile"
      title={tr('profile.settingsTitle')}
      description={tr('profile.settingsDescription')}
    >
      <div className="workspace-profile-context">
        <h3>{tr('profile.observedContext')}</h3>
        <dl>
          {rows.map(([field, label]) => (
            <React.Fragment key={field}>
              <dt>{tr(label)}</dt>
              <dd>{shown(context[field], tr('profile.notAvailable'))}</dd>
            </React.Fragment>
          ))}
          <dt>{tr('profile.context.editorMode')}</dt>
          <dd>
            {shown(context.editorType, tr('profile.notAvailable'))} · {shown(context.mode, tr('profile.notAvailable'))}
          </dd>
        </dl>
        <details className="workspace-profile-technical">
          <summary>{tr('profile.technicalContext')}</summary>
          <dl>
            {details.map(([field, label]) => (
              <React.Fragment key={field}>
                <dt>{tr(label)}</dt>
                <dd>{shown(context[field], tr('profile.notAvailable'))}</dd>
              </React.Fragment>
            ))}
          </dl>
        </details>
        {onRefresh && (
          <Action variant="quiet" icon={RefreshCw} disabled={disabled} onClick={onRefresh}>
            {tr(refreshing ? 'profile.refreshingContext' : 'profile.refreshContext')}
          </Action>
        )}
      </div>

      <WorkspaceHandoffHelp capabilities={capabilities} tr={tr} />

      <p className="workspace-profile-source">{tr('profile.workflow.' + workflow)}</p>
      <div className="workspace-profile-storage" data-storage={profile?.storage || 'session'}>
        {tr(profile?.storage === 'local' ? 'profile.storageLocal' : 'profile.storageSession')}
      </div>

      <div className="workspace-profile-actions">
        <Action variant="quiet" onClick={onClose}>{tr('profile.close')}</Action>
      </div>
    </Section>
  );
}
