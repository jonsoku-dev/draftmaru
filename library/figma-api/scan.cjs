const fs = require('node:fs');
const { createRequire } = require('node:module');
// A path inside another TypeScript package resolves that package by its own name.
const load = process.argv[2] ? createRequire(process.argv[2]) : require;
if (load('typescript').version !== '7.1.2') throw new Error('Coverage requires TypeScript 7.1.2');
const ts = load('typescript/ast');
const { API } = load('typescript/sync');
const api = new API();
const sources = JSON.parse(fs.readFileSync(0, 'utf8'));
const references = [];
function pathOf(node) {
  if (ts.isIdentifier(node)) return node.text;
  if (ts.isPropertyAccessExpression(node)) {
    const parent = pathOf(node.expression);
    return parent && `${parent}.${node.name.text}`;
  }
  if (ts.isElementAccessExpression(node) && ts.isStringLiteral(node.argumentExpression)) {
    const parent = pathOf(node.expression);
    return parent && `${parent}.${node.argumentExpression.text}`;
  }
  return null;
}
for (const source of sources) {
  if (api.transpileModule(source.text, {fileName: 'source.js', reportDiagnostics: true}).diagnostics?.length) throw new Error(`Cannot parse coverage source: ${source.path}`);
  const ast = api.createSourceFile('source.js', source.text).sourceFile;
  function visit(node) {
    if (ts.isPropertyAccessExpression(node) || (ts.isElementAccessExpression(node) && ts.isStringLiteral(node.argumentExpression))) {
      const path = pathOf(node);
      const name = ts.isPropertyAccessExpression(node) ? node.name.text : node.argumentExpression.text;
      const position = ast.getLineAndCharacterOfPosition(node.getStart(ast));
      references.push({path: source.path, line: position.line + 1, column: position.character + 1,
        name, qualified: path && path.startsWith('figma.') ? path : null,
        syntax: node.getText(ast), usage: ts.isCallExpression(node.parent) && node.parent.expression === node ? 'call-expression' : 'property-reference'});
    }
    node.forEachChild(visit);
  }
  visit(ast);
}
api.close();
process.stdout.write(JSON.stringify(references));
