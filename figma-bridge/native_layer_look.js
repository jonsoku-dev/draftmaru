/* What a person sees of one layer, for the check that a repeated card looks the same as an instance. */
// Every property that shows, with the value that a reading leaves out. A test compares the list with the properties of the design-ops contract.
const NATIVE_LOOK_USUAL = {
  visible: true, opacity: 1, blendMode: 'PASS_THROUGH', isMask: false, maskType: 'ALPHA', fills: [], strokes: [], effects: [],
  fillStyleId: '', strokeStyleId: '', effectStyleId: '', gridStyleId: '', boundVariables: {}, explicitVariableModes: {},
  strokeWeight: 1, strokeTopWeight: 1, strokeRightWeight: 1, strokeBottomWeight: 1, strokeLeftWeight: 1, strokeAlign: 'INSIDE', strokeCap: 'NONE', strokeJoin: 'MITER', strokeMiterLimit: 4,
  dashPattern: [], complexStrokeProperties: { type: 'BASIC' }, variableWidthStrokeProperties: null,
  cornerRadius: 0, topLeftRadius: 0, topRightRadius: 0, bottomRightRadius: 0, bottomLeftRadius: 0, cornerSmoothing: 0,
  arcData: { startingAngle: 0, endingAngle: 6.2831854820251465, innerRadius: 0 }, innerRadius: null, pointCount: null, booleanOperation: null, vectorNetwork: null, handleMirroring: 'NONE',
  transform3d: { type: 'NONE' }, transformOrigin: { x: { unit: 'PERCENT', value: 50 }, y: { unit: 'PERCENT', value: 50 } }, scene3d: null, transformModifiers: [], manualKeyframeTracks: {}, animationStyles: [],
  clipsContent: false, overflowDirection: 'NONE', numberOfFixedChildren: 0, layoutGrids: [], guides: [], scaleFactor: 1,
  layoutMode: 'NONE', layoutWrap: 'NO_WRAP', paddingTop: 0, paddingRight: 0, paddingBottom: 0, paddingLeft: 0, itemSpacing: 0, counterAxisSpacing: null,
  primaryAxisAlignItems: 'MIN', counterAxisAlignItems: 'MIN', counterAxisAlignContent: 'AUTO', itemReverseZIndex: false, strokesIncludedInLayout: false,
  gridRowSizes: [], gridColumnSizes: [], gridRowGap: 0, gridColumnGap: 0, gridAutoTracks: 'NONE', gridItemsPositioning: 'MANUAL',
  layoutPositioning: 'AUTO', layoutSizingHorizontal: 'FIXED', layoutSizingVertical: 'FIXED', minWidth: null, maxWidth: null, minHeight: null, maxHeight: null,
  gridRowSpan: 1, gridColumnSpan: 1, gridChildHorizontalAlign: 'AUTO', gridChildVerticalAlign: 'AUTO', constraints: { horizontal: 'MIN', vertical: 'MIN' }, targetAspectRatio: null,
  characters: '', textAutoResize: 'WIDTH_AND_HEIGHT', textAlignHorizontal: 'LEFT', textAlignVertical: 'TOP', textTruncation: 'DISABLED', maxLines: null,
  leadingTrim: 'NONE', hangingList: false, hangingPunctuation: false, textPathStartData: null,
};
const NATIVE_LOOK_USUAL_TEXT = {
  fontName: null, fontSize: null, lineHeight: { unit: 'AUTO' }, letterSpacing: { unit: 'PERCENT', value: 0 }, fills: null, textStyleId: '', fillStyleId: '', boundVariables: {},
  textCase: 'ORIGINAL', textDecoration: 'NONE', textDecorationStyle: null, textDecorationOffset: null, textDecorationThickness: null, textDecorationColor: null, textDecorationSkipInk: null,
  listOptions: { type: 'NONE' }, listSpacing: 0, indentation: 0, paragraphIndent: 0, paragraphSpacing: 0, textWrapStyle: 'AUTO', hyperlink: null, openTypeFeatures: {},
};
let nativeLookTextFields = null;

function nativeUnusual(read, usual) {
  const found = {};
  for (const field of Object.keys(usual)) {
    let value;
    try { value = read(field); } catch (_) { value = 'unreadable'; }
    if (typeof value === 'symbol') value = 'mixed';
    if (value === undefined || value === null) continue;
    const text = JSON.stringify(value);
    if (text !== JSON.stringify(usual[field])) found[field] = JSON.parse(text);
  }
  return found;
}

// An icon has thousands of points, and only whether they are the same matters.
function nativeLookDigest(value) {
  const text = JSON.stringify(value);
  let a = 5381, b = 52711;
  for (let index = 0; index < text.length; index++) {
    const unit = text.charCodeAt(index);
    a = Math.imul(a, 33) ^ unit;
    b = Math.imul(b, 31) + unit | 0;
  }
  return `${text.length}:${(a >>> 0).toString(16)}:${(b >>> 0).toString(16)}`;
}

/* The place of a layer in its parent. Figma counts the layers of a group from outside the group. */
function nativeLookPlace(node) {
  const own = node.relativeTransform, at = ['GROUP', 'BOOLEAN_OPERATION', 'TRANSFORM_GROUP'].includes(node.parent?.type) && node.parent.relativeTransform;
  if (!own || !at) return own;
  const [[a, c, e], [b, d, f]] = at, k = a * d - b * c;
  const back = [[d / k, -c / k, (c * f - d * e) / k], [-b / k, a / k, (b * e - a * f) / k]];
  return back.map((row, r) => [0, 1, 2].map(at => row[0] * own[0][at] + row[1] * own[1][at] + (at === 2 ? back[r][2] : 0)));
}

/* A reading passes its row, so that nothing is read twice. */
function nativeLayerLook(node, row = {}) {
  const look = nativeUnusual(field => row[field] !== undefined ? row[field] : field in node ? node[field] : undefined, NATIVE_LOOK_USUAL);
  if (look.vectorNetwork) look.vectorNetwork = nativeLookDigest(look.vectorNetwork);
  look.kind = ['FRAME', 'GROUP', 'COMPONENT', 'INSTANCE'].includes(node.type) ? 'FRAME' : node.type;
  const round = value => Math.round(value * 1e5) / 1e5 + 0;
  look.size = [round(node.width), round(node.height)];
  const place = nativeLookPlace(node);
  if (place) look.place = place.map(line => line.map(round));
  if (typeof node.getStyledTextSegments === 'function') {
    // An older Figma does not know every field, and refuses the whole call for one of them.
    if (!nativeLookTextFields) nativeLookTextFields = Object.keys(NATIVE_LOOK_USUAL_TEXT).filter(field => { try { node.getStyledTextSegments([field]); return true; } catch (_) { return false; } });
    const runs = node.getStyledTextSegments(nativeLookTextFields);
    look.runs = runs.map(run => ({ ...nativeUnusual(field => run[field], NATIVE_LOOK_USUAL_TEXT), ...(runs.length > 1 ? { end: run.end } : {}) }));
  }
  return look;
}
if (typeof module !== 'undefined') module.exports = { NATIVE_LOOK_USUAL, NATIVE_LOOK_USUAL_TEXT, nativeLayerLook };
