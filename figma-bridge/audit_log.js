/* Read-only diagnostic record for a developer or agent. Nothing here writes a document. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.FlowAuditLog = api;
})(typeof globalThis === 'undefined' ? this : globalThis, function () {
  const SCHEMA = 'figma-flow-audit-log-v1';
  const SECRET_QUERY = /([?&](?:access_token|refresh_token|id_token|sync_token|local_sync_token|chat_token|token|api_key|apikey|key|secret|password|capability|bearer|auth)=)[^&#\s"'<>]*/gi;
  const HOME_PATH = /(?:\/Users\/[^/\s"'<>]+|\/home\/[^/\s"'<>]+|[A-Za-z]:\\Users\\[^\\/\s"'<>]+)/g;

  function redactText(value) {
    return String(value)
      .replace(/([a-z][a-z0-9+.-]*:\/\/)[^/\s"'<>]+@/gi, '$1')
      .replace(HOME_PATH, '[home]')
      .replace(SECRET_QUERY, '$1[redacted]')
      .replace(/Bearer\s+[A-Za-z0-9._~+/=-]{6,}/g, 'Bearer [redacted]');
  }

  function asObject(value) {
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  }

  function textOrNull(value) {
    return typeof value === 'string' && value ? redactText(value) : null;
  }

  function pairingView(value) {
    const source = asObject(value);
    const state = textOrNull(source.state || source.status);
    const freshness = textOrNull(source.freshness);
    return {state: state, freshness: freshness, observed: Boolean(state || freshness)};
  }

  function lifecycleView(value) {
    if (!Array.isArray(value)) return {events: [], observed: false};
    return {
      observed: true,
      events: value.filter((event) => event && typeof event === 'object').map((event) => ({
        phase: textOrNull(event.phase) || 'unknown',
        status: textOrNull(event.status) || 'unknown',
        error: event.error == null || event.error === '' ? null : redactText(event.error),
        time: textOrNull(event.time),
      })),
    };
  }

  function uncertaintyView(value, events) {
    const reasons = [];
    let observed = false;
    let blocked = null;
    const source = asObject(value);
    if (typeof source.blocked_write === 'boolean') {
      observed = true;
      blocked = source.blocked_write;
      if (Array.isArray(source.reasons)) {
        for (const reason of source.reasons) {
          const text = redactText(reason);
          if (text && !reasons.includes(text)) reasons.push(text);
        }
      }
    }
    for (const event of events) {
      if (event.error && (event.status === 'blocked' || event.phase === 'uncertain')) {
        if (!reasons.includes(event.error)) reasons.push(event.error);
        if (blocked == null) blocked = true;
        observed = true;
      }
    }
    return {blocked_write: blocked, reasons: reasons, observed: observed};
  }

  function rowsView(value, mapRow) {
    if (!Array.isArray(value)) return {rows: [], observed: false};
    return {rows: value.filter((row) => row && typeof row === 'object').map(mapRow), observed: true};
  }

  function nativeCoverage(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const coverage = value.coverage && typeof value.coverage === 'object' ? value.coverage : null;
    const nodes = Array.isArray(value.nodes) ? value.nodes : [];
    if (!coverage && !nodes.length) return null;
    const nodeIds = [];
    const addId = (id) => {
      if (typeof id === 'string' && id && !nodeIds.includes(id)) nodeIds.push(id);
    };
    const listed = coverage && (coverage.nodeIds || coverage.node_ids);
    if (Array.isArray(listed)) listed.forEach(addId);
    nodes.forEach((node) => addId(node && node.id));
    const fields = [];
    const addField = (field) => {
      if (typeof field === 'string' && field && field !== 'id' && !fields.includes(field)) fields.push(redactText(field));
    };
    if (coverage && Array.isArray(coverage.fields) && coverage.fields.length) coverage.fields.forEach(addField);
    else nodes.forEach((node) => node && typeof node === 'object' && Object.keys(node).forEach(addField));
    const omittedSource = coverage && Array.isArray(coverage.omitted) ? coverage.omitted : (Array.isArray(value.omitted) ? value.omitted : []);
    const omitted = omittedSource.map((item) => redactText(item));
    const profile = coverage && typeof coverage.profile === 'string' && coverage.profile
      ? coverage.profile
      : (value.schema === 'figma-flow-native-read-summary-v1' ? 'summary' : 'full');
    const complete = coverage && typeof coverage.complete === 'boolean' ? coverage.complete : profile !== 'summary';
    return {profile: profile, node_ids: nodeIds, fields: fields, omitted: omitted, complete: complete};
  }

  function buildAuditRecord(input) {
    const source = asObject(input);
    const pairing = pairingView(source.pairing);
    const lifecycle = lifecycleView(source.lifecycle);
    const uncertainty = uncertaintyView(source.uncertainty, lifecycle.events);
    const summary = rowsView(source.input_summary, (row) => ({
      ref: textOrNull(row.ref || row.path) || '',
      kind: textOrNull(row.kind) || 'file',
      status: textOrNull(row.status) || '',
      source: textOrNull(row.source) || '',
    }));
    const dependencies = rowsView(source.dependency_freshness, (row) => ({
      label: textOrNull(row.label || row.path || row.ref) || '',
      freshness: textOrNull(row.freshness || row.state) || '',
    }));
    const native = nativeCoverage(source.native_read);
    const page = asObject(source.page);
    const record = {
      schema: SCHEMA,
      plugin_version: textOrNull(source.plugin_version),
      file_key: textOrNull(source.file_key),
      page: {id: textOrNull(source.page_id) || textOrNull(page.id), name: textOrNull(source.page_name) || textOrNull(page.name)},
      task_key: textOrNull(source.task_key),
      revision: textOrNull(source.revision),
      operation_id: textOrNull(source.operation_id),
      pairing: {state: pairing.state, freshness: pairing.freshness},
      runtime_freshness: textOrNull(source.runtime_freshness),
      lifecycle: lifecycle.events,
      uncertainty: {blocked_write: uncertainty.blocked_write, reasons: uncertainty.reasons},
      input_summary: summary.rows,
      dependency_freshness: dependencies.rows,
      native_read: native,
      unobserved: [],
    };
    const gaps = [
      ['plugin-version', record.plugin_version, '플러그인 버전이 이 내보내기에 없다.'],
      ['file-key', record.file_key, '파일 키가 이 내보내기에 없다.'],
      ['page-id', record.page.id, '페이지 ID가 이 내보내기에 없다.'],
      ['page-name', record.page.name, '페이지 이름이 이 내보내기에 없다.'],
      ['task-key', record.task_key, '작업 키가 이 내보내기에 없다.'],
      ['revision', record.revision, '리비전이 이 내보내기에 없다.'],
      ['operation-id', record.operation_id, '작업 식별자가 이 내보내기에 없다.'],
      ['pairing', pairing.observed, '페어링 상태가 이 내보내기에 없다.'],
      ['runtime-freshness', record.runtime_freshness, '런타임 신선도가 이 내보내기에 없다.'],
      ['lifecycle', lifecycle.observed, '실행 단계가 이 내보내기에 없다.'],
      ['blocked-write', uncertainty.observed, '불확실 쓰기 차단 이유가 이 내보내기에 없다.'],
      ['input-summary', summary.observed, '입력 요약 행이 이 내보내기에 없다.'],
      ['dependency-freshness', dependencies.observed, '의존성 신선도 표시가 이 내보내기에 없다.'],
      ['native-read', native, '요약 또는 전체 네이티브 읽기가 이 내보내기에 없다.'],
    ];
    for (const [check, present, reason] of gaps) {
      if (!present) record.unobserved.push({check: check, reason: reason});
    }
    record.unobserved.push({check: 'live-figma-panel', reason: '이 내보내기를 만드는 동안 실제 Figma 패널은 관찰하지 않았다.'});
    return record;
  }

  function renderMarkdown(record, json, translate) {
    const localized = (key, fallback) => {
      const text = translate?.(key);
      return text && text !== key ? text : fallback;
    };
    const copy = (key, fallback) => localized('graph.auditReport.' + key, fallback);
    const none = copy('none', '없음');
    const show = value => value == null || value === '' ? none : String(value);
    const yesNo = value => value ? copy('yes', '예') : copy('no', '아니오');
    const code = (prefix, value) => value ? localized(prefix + value, value) : value;
    const freshness = value => show(code('graph.auditReport.freshness.', value));
    function phase(value) {
      if (value === 'native-summary') return localized('graph.summaryRead', value);
      if (value === 'result') return localized('workspace.journalPhase.result-received', value);
      return localized('workspace.journalPhase.' + value, code('workspace.op.', value));
    }
    const lines = [
      '# ' + copy('title', 'Figma Flow 진단 기록'),
      '',
      copy('intro', '이 기록은 문서를 바꾸지 않는 읽기 전용 내보내기입니다. 같은 사실은 아래 JSON에 있습니다.'),
      '',
      '- ' + copy('schema', '스키마') + ': ' + record.schema,
      '- ' + copy('version', '플러그인 버전') + ': ' + show(record.plugin_version),
      '- ' + copy('file', '파일 키') + ': ' + show(record.file_key),
      '- ' + copy('page', '페이지 ID') + ': ' + show(record.page.id),
      '- ' + copy('pageName', '페이지 이름') + ': ' + show(record.page.name),
      '- ' + copy('task', '작업 키') + ': ' + show(record.task_key),
      '- ' + copy('revision', '리비전') + ': ' + show(record.revision),
      '- ' + copy('operation', '작업 식별자') + ': ' + show(record.operation_id),
      '',
      '## ' + copy('pairingHeading', '페어링과 신선도'),
      '',
      '- ' + copy('pairing', '페어링') + ': ' + show(code('graph.auditReport.pairingState.', record.pairing.state)),
      '- ' + copy('pairingFreshness', '페어링 신선도') + ': ' + freshness(record.pairing.freshness),
      '- ' + copy('runtimeFreshness', '런타임 신선도') + ': ' + freshness(record.runtime_freshness),
      '',
      '## ' + copy('lifecycle', '실행 단계'),
      '',
    ];
    if (!record.lifecycle.length) lines.push(copy('noLifecycle', '기록된 단계가 없습니다.'));
    for (const event of record.lifecycle) {
      lines.push('- ' + phase(event.phase) + ' · ' + code('graph.auditReport.status.', event.status) + ' · ' + show(event.time));
      lines.push('  ' + copy('error', '오류') + ': ' + show(event.error));
    }
    lines.push('', '## ' + copy('uncertain', '불확실 쓰기'), '', '- ' + copy('blockedWrite', '쓰기 차단') + ': ' + (record.uncertainty.blocked_write == null ? copy('unknown', '알 수 없음') : yesNo(record.uncertainty.blocked_write)));
    if (!record.uncertainty.reasons.length) lines.push('- ' + copy('reason', '이유') + ': ' + none);
    for (const reason of record.uncertainty.reasons) lines.push('- ' + copy('reason', '이유') + ': ' + code('graph.auditReport.reason.', reason));
    lines.push('', '## ' + copy('input', '입력 요약'), '');
    if (!record.input_summary.length) lines.push(copy('noInput', '요약 행이 없습니다.'));
    for (const row of record.input_summary) lines.push('- ' + row.ref + ' · ' + code('workspace.assetKind.', row.kind) + ' · ' + code('workspace.assetStatus.', row.status) + ' · ' + row.source);
    lines.push('', '## ' + copy('dependency', '의존성 신선도'), '');
    if (!record.dependency_freshness.length) lines.push(copy('noDependency', '표시할 의존성이 없습니다.'));
    for (const row of record.dependency_freshness) lines.push('- ' + row.label + ': ' + code('workspace.dependencyState.', row.freshness));
    lines.push('', '## ' + copy('native', '네이티브 읽기 범위'), '');
    if (!record.native_read) lines.push(copy('noNative', '요약 또는 전체 읽기가 이 내보내기에 없습니다.'));
    else {
      const read = record.native_read;
      lines.push('- ' + copy('profile', '프로파일') + ': ' + code('graph.auditReport.profile.', read.profile));
      lines.push('- ' + copy('complete', '완료') + ': ' + yesNo(read.complete));
      lines.push('- ' + copy('nodes', '노드') + ': ' + (read.node_ids.join(', ') || none));
      lines.push('- ' + copy('fields', '필드') + ': ' + (read.fields.map(field => code('graph.field.', field)).join(', ') || none));
      lines.push('- ' + copy('omitted', '빠뜨린 닫힘') + ': ' + (read.omitted.map(field => code('graph.auditReport.omitted.', field)).join(', ') || none));
    }
    lines.push('', '## ' + copy('unobserved', '관찰하지 않은 검사'), '');
    for (const item of record.unobserved) lines.push('- ' + item.check + ': ' + copy('gap.' + item.check, item.reason));
    lines.push('', '## ' + copy('json', '같은 사실의 JSON'), '', '```json', json, '```', '');
    return lines.join('\n');
  }

  function renderAuditExport(input, translate) {
    const record = buildAuditRecord(input);
    const json = JSON.stringify(record, null, 2);
    const markdown = renderMarkdown(record, json, translate);
    return {schema: SCHEMA, record: record, json: json, markdown: markdown, text: markdown};
  }

  return {SCHEMA: SCHEMA, buildAuditRecord: buildAuditRecord, renderAuditExport: renderAuditExport};
});
