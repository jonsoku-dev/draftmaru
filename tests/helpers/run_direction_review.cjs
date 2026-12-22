/* Runs a prepared direction-review bundle against the build-read host and writes the readback the plugin would save.
   usage: node run_direction_review.cjs PREPARED_FOLDER. The host is API-shaped; this is never evidence from Figma. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {host} = require('./finalize_native_build_reads.cjs');

const folder = process.argv[2];
const packet = JSON.parse(fs.readFileSync(path.join(folder, 'packet.json'), 'utf8'));
const {figma} = host(packet);
const Node = figma.currentPage.constructor;
const flows = node => ['HORIZONTAL', 'VERTICAL'].includes(node.layoutMode);

/* Figma lays auto layout out by itself: stack the children and hug them where the sizing mode says AUTO. */
function arrange(node) {
  node.children.forEach(arrange);
  if (node.type !== 'TEXT') for (const field of ["fontName", "fontSize", "lineHeight", "letterSpacing", "characters"]) delete node[field];
  if (!flows(node) || !node.children.length) return;
  const row = node.layoutMode === 'HORIZONTAL', main = row ? 'width' : 'height', cross = row ? 'height' : 'width';
  const [before, after, top, bottom] = row ? ['paddingLeft', 'paddingRight', 'paddingTop', 'paddingBottom'] : ['paddingTop', 'paddingBottom', 'paddingLeft', 'paddingRight'];
  const children = node.children.filter(child => child.layoutPositioning !== 'ABSOLUTE' && child.visible);
  const used = children.reduce((sum, child) => sum + child[main], 0) + node.itemSpacing * (children.length - 1);
  if (node.primaryAxisSizingMode === 'AUTO') node[main] = used + node[before] + node[after];
  if (node.counterAxisSizingMode === 'AUTO') node[cross] = Math.max(node['min' + cross[0].toUpperCase() + cross.slice(1)] || 0, ...children.map(child => child[cross] + node[top] + node[bottom]));
  let at = node.primaryAxisAlignItems === 'CENTER' ? (node[main] - used) / 2 : node[before];
  for (const child of children) {
    child[row ? 'x' : 'y'] = at;
    child[row ? 'y' : 'x'] = node.counterAxisAlignItems === 'CENTER' ? (node[cross] - child[cross]) / 2 : node[top];
    at += child[main] + node.itemSpacing;
  }
}
Object.defineProperty(Node.prototype, 'absoluteBoundingBox', {get() {
  if (['PAGE', 'DOCUMENT'].includes(this.type)) return undefined;
  let {x, y} = this;
  for (let node = this.parent; node && !['PAGE', 'DOCUMENT'].includes(node.type); node = node.parent) { x += node.x; y += node.y; }
  return {x, y, width: this.width, height: this.height};
}});
// The plugin places the component library by its laid-out height, so a top-level frame answers with the current layout.
const createFrame = figma.createFrame;
figma.createFrame = () => {
  const frame = createFrame();
  let height = frame.height, busy = false;
  Object.defineProperty(frame, 'height', {enumerable: true, set(value) { height = value; }, get() {
    if (!busy && this.parent?.type === 'PAGE') { busy = true; arrange(this); busy = false; }
    return height;
  }});
  return frame;
};
const load = Node.prototype.loadAsync;
Node.prototype.loadAsync = async function () { arrange(this); return load.call(this); };
figma.base64Decode = text => new Uint8Array(Buffer.from(text, 'base64'));
figma.base64Encode = bytes => Buffer.from(bytes).toString('base64');
figma.createImage = bytes => ({hash: require('node:crypto').createHash('sha1').update(bytes).digest('hex')});
figma.getImageByHash = hash => ({hash});
const messages = [];
figma.ui.postMessage = message => messages.push(message);
vm.runInNewContext(fs.readFileSync(path.join(folder, 'plugin/code.js'), 'utf8'), {figma, __html__: ''});
figma.ui.onmessage({type: 'draft-review'}).then(() => {
  const readback = messages.find(message => message.type === 'readback');
  if (!readback) throw Error(messages.map(message => message.message).filter(Boolean).at(-1));
  fs.writeFileSync(path.join(folder, 'readback.json'), JSON.stringify(readback.data));
}).catch(error => { console.error(error.message); process.exitCode = 1; });
