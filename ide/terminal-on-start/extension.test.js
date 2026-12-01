'use strict';
// Run with: node --test ide/terminal-on-start/extension.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const Module = require('node:module');

const MAIN = require.resolve('./extension.js');

/** Loads extension.js against a fake `vscode` module that records commands. */
function load(knownIds) {
  const calls = [];
  const fake = {
    commands: {
      getCommands: async () => knownIds,
      executeCommand: async (id) => {
        calls.push(id);
      },
    },
  };
  const realLoad = Module._load;
  Module._load = (request, ...rest) => (request === 'vscode' ? fake : realLoad(request, ...rest));
  delete require.cache[MAIN];
  try {
    return { ext: require(MAIN), calls };
  } finally {
    Module._load = realLoad;
  }
}

test('moves the panel to the bottom, then shows the terminal', async () => {
  const { ext, calls } = load(['workbench.action.positionPanelBottom']);
  await ext.activate();
  assert.deepEqual(calls, [
    'workbench.action.positionPanelBottom',
    'workbench.action.terminal.focus',
  ]);
});

test('still shows the terminal when the position command does not exist', async () => {
  const { ext, calls } = load([]);
  await ext.activate();
  assert.deepEqual(calls, ['workbench.action.terminal.focus']);
});
