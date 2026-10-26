const assert = require('node:assert/strict');
const test = require('node:test');
const { applySyncedOverlaySettings } = require('../synced_settings.js');

const defaults = { fontSize: 42, toggleWindowHotkey: 'num5', gamepadJitenApiKey: '', weburl2: 'ws://x', engine_v2: 'oneocr' };

test('synced overlay settings apply known portable keys only', () => {
  const applied = [];
  const keys = applySyncedOverlaySettings(
    { fontSize: 50, toggleWindowHotkey: 'num9', gamepadJitenApiKey: 'secret', weburl2: 'ws://evil', engine_v2: 'x', unknown: 1 },
    defaults,
    (key, value) => applied.push([key, value]),
    ['engine_v2'],
  );
  assert.deepEqual(keys, ['fontSize', 'toggleWindowHotkey']);
  assert.deepEqual(applied, [['fontSize', 50], ['toggleWindowHotkey', 'num9']]);
});

test('one failing setting does not stop the rest', () => {
  const applied = [];
  applySyncedOverlaySettings({ fontSize: 50, toggleWindowHotkey: 'num9' }, defaults, (key) => {
    if (key === 'fontSize') throw new Error('boom');
    applied.push(key);
  });
  assert.deepEqual(applied, ['toggleWindowHotkey']);
});

test('non-object payloads are ignored', () => {
  assert.deepEqual(applySyncedOverlaySettings(null, defaults, () => assert.fail()), []);
  assert.deepEqual(applySyncedOverlaySettings(['fontSize'], defaults, () => assert.fail()), []);
});
