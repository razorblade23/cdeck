/**
 * The `zIndex` of what can lie over a page or a Terminal. Each is above those before it, except
 * `wideDialog`, which is level with `terminalNotice`.
 */
export const LAYERS = {
  overBoardPanel: 9, // the Task panel over the board, below all that is opened from it
  terminalNotice: 10, // above the terminal's own layers
  wideDialog: 10, // a dialog outside the phone layout
  sessionsMenu: 20,
  headerMenu: 25,
  cardMenu: 25, // a menu opened from a Card's action bar, over the Cards below it
  taskPanel: 26, // full screen, in the phone layout
  editorPanel: 26, // the Workflow editor's side panel, a bottom sheet in the phone layout
  selectText: 27, // fills the window, over the Terminal and its page's bar
  fileDialog: 28, // makes or renames a Workflow file, above the editor's panel
  phoneDialog: 28, // above the Task panel, from which dialogs are opened
  quickCapture: 30,
  tooltip: 40, // names the control under the pointer or finger, over all of these
}
