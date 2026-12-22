import React, { createContext, useContext, useId } from 'react';
import {
  CircleCheck,
  CircleAlert,
  LoaderCircle,
  Info,
  ChevronRight,
} from 'lucide-react';
import { panelDesignMetrics } from './panelContracts.mjs';

export const PanelContext = createContext(null);
const localeNames = { ko: '한국어', en: 'English', ja: '日本語' };

export function LanguageSelect({ id, value, onChange, automatic = false, disabled = false }) {
  const { t } = useContext(PanelContext);
  return (
    <label className="workspace-toolbar">
      <span>{t('workspace.language')}</span>
      <select id={id} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
        {automatic && <option value="auto">{t('relay.language.auto')}</option>}
        {__FLOW_LOCALES__.map((code) => (
          <option key={code} value={code} lang={code}>
            {localeNames[code] || code}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Shell({ view, title, description, children }) {
  const { locale, setLocale } = useContext(PanelContext);
  return (
    <>
      {/* Figma's window chrome already shows the product name; keep it for assistive tech only. */}
      <header className="masthead panel-shell" aria-label={__FLOW_DISPLAY_NAME__}>
        <LanguageSelect id="workspace-locale" value={locale} onChange={setLocale} />
      </header>
      <main id="panel-content" className={'workspace view-' + view}>
        <div className="intro">
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
        {children}
      </main>
    </>
  );
}

export function Action({ variant = 'secondary', icon: Icon, children, className = '', ...props }) {
  return (
    <button
      type="button"
      {...props}
      className={['panel-action', variant, className].filter(Boolean).join(' ')}
    >
      {Icon && <Icon size={panelDesignMetrics.iconStandard} strokeWidth={panelDesignMetrics.iconStrokeNavigation} aria-hidden="true" />}
      {children}
    </button>
  );
}
export function Section({ title, description, className = '', children, ...props }) {
  const heading = useId();
  return (
    <section
      aria-labelledby={title ? heading : undefined}
      {...props}
      className={'work-section ' + className}
    >
      {title && <h2 id={heading}>{title}</h2>}
      {description && <p>{description}</p>}
      {children}
    </section>
  );
}
export function Notice({ state = 'ready', title, body, children, className = '', ...props }) {
  const Icon = { busy: LoaderCircle, success: CircleCheck, error: CircleAlert }[state] || Info;
  return (
    <section
      role="status"
      aria-live="polite"
      aria-atomic="true"
      data-state={state}
      {...props}
      className={'status panel-status ' + className}
    >
      {title && (
        <div className="status-title">
          <Icon size={panelDesignMetrics.iconStandard} aria-hidden="true" />
          {title}
        </div>
      )}
      {body && <p className="status-body">{body}</p>}
      {children}
    </section>
  );
}
export function Disclosure({ title, children, className = '', ...props }) {
  return (
    <details className={'details ' + className} {...props}>
      <summary>
        <ChevronRight size={panelDesignMetrics.iconMedium} aria-hidden="true" />
        {title}
      </summary>
      {children}
    </details>
  );
}
export function PreviewStrip({ items = [], className = '', ...props }) {
  const safe = items.filter(
    (item) =>
      typeof item.src === 'string' &&
      item.src.startsWith('data:image/png;base64,') &&
      item.src.length <= 600000,
  );
  if (!safe.length) return null;
  return (
    <div className={'preview-strip ' + className} {...props}>
      {safe.map((item, n) => (
        <figure key={n}>
          <img src={item.src} alt={item.alt ?? item.title} />
          <figcaption>{item.caption ?? item.title}</figcaption>
        </figure>
      ))}
    </div>
  );
}
