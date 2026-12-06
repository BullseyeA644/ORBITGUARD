import assert from 'node:assert/strict';
import test from 'node:test';
import { detectWebGL2 } from './webglSupport.mjs';

test('WebGL2 disabled: never mount Canvas', () => {
  assert.equal(detectWebGL2(() => ({getContext: () => null})), false);
});
test('WebGL2 access throws: never mount Canvas', () => {
  assert.equal(detectWebGL2(() => { throw new Error('blocked'); }), false);
});
test('WebGL2 works: allow Canvas and release probe context', () => {
  let released = false;
  const gl = {getExtension: () => ({loseContext: () => { released = true; }})};
  assert.equal(detectWebGL2(() => ({getContext: mode => mode === 'webgl2' ? gl : null})), true);
  assert.equal(released, true);
});
