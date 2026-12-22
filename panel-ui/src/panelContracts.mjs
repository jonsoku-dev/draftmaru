import panelGraph from '../../library/panel-design/contracts.json' with { type: 'json' };
import designGraph from '../../library/panel-design/tokens.json' with { type: 'json' };
import activityGraph from '../../specs/workspace-activity/graph.json' with { type: 'json' };

function contractNode(graph, id) {
  const matches = graph.nodes.filter((node) => node.id === id);
  if (matches.length !== 1) throw new Error(`Expected one panel contract node: ${id}`);
  return matches[0];
}

if (panelGraph.schema !== 'figma-flow-panel-contract-graph-v1' || activityGraph.version !== 1) {
  throw new Error('Unsupported panel domain contract graph');
}

const dependencyContract = contractNode(panelGraph, 'dependency-artifacts');
export const dependencyArtifacts = Object.freeze([...dependencyContract.values]);
export const dependencyRelation = dependencyContract.relation;
export const dependencyDirections = Object.freeze([...dependencyContract.directions]);
const assetStatusRows = contractNode(panelGraph, 'asset-inventory-statuses').statuses;
export const assetProblemStatuses = Object.freeze(assetStatusRows.filter(({ severity }) => severity === 'problem').map(({ value }) => value));
export const workspaceActivityContract = Object.freeze(contractNode(activityGraph, 'CONTRACT-ACTIVITY-01'));
const designSurface = designGraph.surfaces.find((surface) => surface.id === 'panel-workbench');
const designTokens = new Map(designGraph.tokens.map((token) => [token.id, token]));
export const panelDesignMetrics = Object.freeze(Object.fromEntries(
  Object.entries(designSurface?.metrics || {}).map(([key, tokenId]) => {
    const value = designTokens.get(tokenId)?.light;
    const parsed = Number.parseFloat(value);
    if (!Number.isFinite(parsed)) throw new Error(`Unknown panel design metric token: ${tokenId}`);
    return [key, parsed];
  }),
));
