/* An operation reads the page after its last write. What someone changes during that read must not be reported as applied. */

/* Notes what the rows hold now, and returns a function that lists the rows that hold something else later.
   `read` covers only what the operation wrote, so that another edit in the same moment does not count. */
function nativeLateChanges(rows) {
  const pageOf = node => { let at = node; while (at && at.type !== 'PAGE') at = at.parent; return at?.id || null; };
  const look = ({ node, read }) => {
    try { return JSON.stringify([node ? pageOf(node) : null, read()]); } catch (_) { return null; }
  };
  const value = text => text === null ? null : JSON.parse(text)[1];
  const written = rows.map(row => ({ row, id: row.node?.id, name: row.node?.name, text: look(row) }));
  return () => written.flatMap(({ row, id, name, text }) => {
    const now = look(row);
    return now === text ? [] : [{ ...(id ? { node_id: id } : {}), ...(row.variable_id ? { variable_id: row.variable_id } : {}), ...(name ? { name } : {}),
      field: row.field, after: value(text), observed: value(now), reason: 'Changed after the last write; not overwritten', plan_sha256: NATIVE_EDIT_SHA256 }];
  });
}

/* Every layer below a layer that this run drew. The place of the drawn layer itself belongs to the person who arranges the page. */
function nativeLateTree(root) {
  // Figma refuses the properties of a variant: they belong to its set.
  const properties = node => node.type === 'COMPONENT_SET' || (node.type === 'COMPONENT' && node.parent.type !== 'COMPONENT_SET') ? node.componentPropertyDefinitions : null;
  const clicks = node => (node.reactions || []).map(({ trigger, actions = [] }) => [trigger?.type, actions.map(action => [action.type, action.destinationId])]);
  return [root, ...root.findAll(() => true)].map(node => ({ node, field: 'layer', read: () => {
    const { place, ...look } = nativeLayerLook(node);
    return [node === root ? null : [node.parent.id, place], look, clicks(node), properties(node)];
  } }));
}

function nativeLateError(figma, changes, kept = true, cause = '') {
  const { name, node_id, variable_id, field } = changes[0];
  const error = Error(`${name ? `"${name}" ` : ''}(${node_id || variable_id}, ${field}) changed while Draftmaru read the page after its last write.` +
    (kept ? ' The edit stays in the file and nothing was undone. Read the page again before another edit.' : '') + (cause && ` The run also failed: ${cause}`));
  error.rollback_conflicts = changes;
  error.readback = { schema: 'draftmaru-native-edit-receipt-v1', status: 'rollback-conflict', mutation_state: 'partial', fileKey: figma.fileKey, pageId: figma.currentPage?.id,
    native_edit: { plan_sha256: NATIVE_EDIT_SHA256, applied: null, operation: 'apply', mutation_state: 'partial',
      operations: changes.map(({ node_id, variable_id, field }) => ({ node_id, variable_id, field, before: null })) }, error: error.message, rollback_conflicts: changes };
  return error;
}
