const { test } = require('node:test');
const assert = require('node:assert');
const { validateAppDefinition } = require('zapier-platform-schema');
const App = require('../index');

test('passes Zapier\'s own app definition check', () => {
  // Functions become references in the exported definition, as Zapier's build does.
  const plain = JSON.parse(JSON.stringify(App, (k, v) => (typeof v === 'function' ? { source: 'return 1' } : v)));
  assert.deepEqual(validateAppDefinition(plain).errors.map((e) => e.stack), []);
});
