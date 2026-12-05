/**
 * The `zIndex` of what can lie over a page or a Terminal. Each is above those before it, except
 * `wideDialog`, which is level with `terminalNotice`.
 */
export const LAYERS = {
  terminalNotice: 10, // above the terminal's own layers
  wideDialog: 10, // a dialog outside the phone layout
  sessionsMenu: 20,
  headerMenu: 25,
  taskPanel: 26, // full screen, in the phone layout
  runDrawer: 26, // over the board, full screen in the phone layout; after the Task panel in the page
  editorPanel: 26, // the Workflow editor's side panel, a bottom sheet in the phone layout
  selectText: 27, // fills the window, over the Terminal and its page's bar
  fileDialog: 28, // makes or renames a Workflow file, above the editor's panel
  phoneDialog: 28, // above the Task panel, from which dialogs are opened
  quickCapture: 30,
}
