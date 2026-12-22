// A control icon as Figma makes it of a pinned SVG: a frame with vectors.
const SVG = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><!-- \ud654\uc0b4\ud45c --><path d="M4 12h16"/></svg>').toString('base64');
const SHAPE = '[["VECTOR",true,3,9,12,0,[{"windingRule":"NONE","data":"M 0 0 L 12 0"}],[{"type":"SOLID"}],[],1]]';

function vectorIcon(data = {controlIconAsset: 'arrow', controlIconSource: SVG, controlIconShape: SHAPE}) {
  const paths = [{type: 'VECTOR', visible: true, x: 3, y: 9, width: 12, height: 0, vectorPaths: [{windingRule: 'NONE', data: 'M 0 0 L 12 0'}], fills: [{type: 'SOLID'}], strokes: [], strokeWeight: 1}];
  return {type: 'FRAME', data, paths, findAll: keep => paths.filter(keep), setPluginData: (name, value) => { data[name] = value; }, getPluginData: name => data[name] || ''};
}

module.exports = {vectorIcon, SVG};
