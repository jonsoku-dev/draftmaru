import React, { useEffect, useReducer, useRef } from 'react';
import { Download, Layers } from 'lucide-react';
import { downloadJson } from './browserUtils.mjs';
import { Action, Disclosure, Notice, PreviewStrip, Section } from './components.jsx';

const initialState = {
  result: null,
  resultKind: null,
  nativeBusy: false,
  notice: { state: 'ready', title: 'production.readyTitle', body: 'production.readyBody', details: '' },
};
const creating = { state: 'busy', title: 'production.creatingTitle', body: 'production.creatingBody', details: '' };
const read = { state: 'success', title: 'production.readTitle', body: 'production.readBody', details: '' };

function reducer(state, action) {
  switch (action.type) {
    case 'create':
      return { ...initialState, nativeBusy: true, notice: creating };
    case 'status': {
      const { message } = action;
      const next = { ...state, nativeBusy: !!message.busy };
      if (state.resultKind === 'failure') return next;
      const details = String(message.message || '');
      const detailsKey = typeof message.messageKey === 'string' &&
        message.messageKey.startsWith('review.native.') ? message.messageKey : '';
      if (message.state === 'error') {
        next.notice = {
          state: 'error',
          title: state.resultKind === 'readback' ? 'rejectedTitle' : 'production.generationFailed',
          body: 'errorBody',
          details,
          detailsKey,
        };
      } else if (state.resultKind === 'readback') {
        next.notice = read;
      } else {
        next.notice = {
          ...(message.busy ? creating : { state: 'ready', title: 'production.createdTitle', body: 'production.readyBody' }),
          details,
          detailsKey,
        };
      }
      return next;
    }
    case 'geometry-failure':
      return {
        ...state,
        result: action.data,
        resultKind: 'failure',
        notice: {
          state: 'error',
          title: 'geometryTitle',
          body: 'geometryBody',
          details: JSON.stringify(action.data, null, 2),
        },
      };
    case 'readback':
      return { ...state, result: action.data, resultKind: 'readback', notice: read };
    case 'send-failure':
      return {
        ...state,
        nativeBusy: false,
        notice: {
          state: 'error',
          title: 'production.generationFailed',
          body: 'errorBody',
          details: action.details,
        },
      };
    default:
      return state;
  }
}

// The standalone plugin of one selected direction; tools/figma_draft.py renders the exploratory review itself.
export default function ReviewPanel({ model, locale, t, send, Shell }) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const run = useRef({ nativeBusy: false, received: false });
  const saving = useRef(false);
  const { candidate } = model;
  const busy = state.nativeBusy;
  const text = (key, params) => t('review.' + key, params);
  const detailKey = state.notice.detailsKey;
  const localizedDetails = detailKey ? t(detailKey) : '';
  const noticeDetails = localizedDetails && localizedDetails !== detailKey ? localizedDetails : state.notice.details;
  const previews = (viewport, caption) => candidate.previews
    .filter((item) => item.viewport === viewport)
    .map((item) => ({
      title: candidate.title,
      src: item.src,
      alt: text('production.previewAlt', { name: candidate.title, viewport: text(viewport) }),
      caption,
    }));
  const mobile = previews('mobile');

  useEffect(() => {
    const current = run.current;
    function receive(event) {
      const message = event.data?.pluginMessage;
      if (!message || typeof message !== 'object') return;
      if (message.type === 'status') {
        current.nativeBusy = !!message.busy;
        dispatch({ type: 'status', message });
        return;
      }
      const { type, data } = message;
      const failure = type === 'geometry-failure' &&
        data?.schema === 'figma-flow-native-geometry-failure-v1' && data.passed === false;
      if (current.received || !(failure || (type === 'readback' && data && typeof data === 'object'))) return;
      current.received = true;
      dispatch({ type, data });
    }
    window.addEventListener('message', receive);
    return () => window.removeEventListener('message', receive);
  }, []);

  function createDrafts() {
    const current = run.current;
    if (current.nativeBusy) return;
    current.nativeBusy = true;
    current.received = false;
    dispatch({ type: 'create' });
    try {
      send({ type: 'draft-review', locale });
    } catch (error) {
      current.nativeBusy = false;
      dispatch({ type: 'send-failure', details: String(error) });
    }
  }

  function saveResult() {
    if (!state.result || saving.current) return;
    saving.current = true;
    setTimeout(() => {
      saving.current = false;
    }, 250);
    downloadJson(
      state.resultKind === 'failure'
        ? 'figma-direction-review-failure.json'
        : 'figma-direction-review-readback.json',
      state.result,
    );
  }

  const makeLabel = text(busy ? 'production.makeBusy' : 'production.make');
  const saveLabel = text(state.resultKind === 'failure' ? 'saveFailure' : 'save');
  return (
    <Shell view="review" title={text('production.heading')} description={candidate.title}>
      <PreviewStrip items={previews('desktop', candidate.title)} />
      <Section title={text('production.createStep')} description={text('production.createBody')}>
        <p className="metadata">
          {text(model.filePinned ? 'exactFile' : 'currentFile')} / {text('pageLabel')}: <span>{model.pageName}</span>
        </p>
        <div className="actions">
          <Action
            id="make"
            variant={state.result ? 'secondary' : 'primary'}
            icon={Layers}
            disabled={busy}
            aria-label={makeLabel}
            onClick={createDrafts}
          >
            {makeLabel}
          </Action>
        </div>
      </Section>
      <Section title={text('readStep')}>
        <Notice
          id="status-panel"
          state={state.notice.state}
          title={text(state.notice.title)}
          body={text(state.notice.body)}
          aria-busy={busy}
        >
          {noticeDetails && (
            <Disclosure id="status-details" title={text('details')}>
              <pre id="status">{noticeDetails}</pre>
            </Disclosure>
          )}
        </Notice>
      </Section>
      <Section title={text('saveStep')} description={text('saveBodyPortable')}>
        <div className="actions">
          <Action
            id="save"
            variant={state.result ? 'primary' : 'secondary'}
            icon={Download}
            disabled={!state.result}
            aria-label={saveLabel}
            onClick={saveResult}
          >
            {saveLabel}
          </Action>
        </div>
      </Section>
      {mobile.length > 0 && (
        <Disclosure title={text('production.mobilePreviews')}>
          <PreviewStrip items={mobile} />
        </Disclosure>
      )}
      <p className="metadata">{text('production.boundary')}</p>
    </Shell>
  );
}
