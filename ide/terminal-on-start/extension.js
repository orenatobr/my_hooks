'use strict';
const vscode = require('vscode');

const POSITION_BOTTOM = 'workbench.action.positionPanelBottom';
const SHOW_TERMINAL = 'workbench.action.terminal.focus';

/**
 * Makes the bottom terminal visible once the window has finished starting.
 * The panel state is restored per workspace, so a window closed with the
 * panel hidden would otherwise reopen without it. "Terminal: Focus Terminal"
 * opens the panel and reuses a restored terminal or creates one.
 */
async function activate() {
  const ids = await vscode.commands.getCommands(true);
  if (ids.includes(POSITION_BOTTOM)) {
    await vscode.commands.executeCommand(POSITION_BOTTOM);
  }
  await vscode.commands.executeCommand(SHOW_TERMINAL);
}

module.exports = { activate };
