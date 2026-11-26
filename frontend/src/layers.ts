/** The `zIndex` of what can lie over a page or a Terminal. Each is above those before it. */
export const LAYERS = {
  terminalNotice: 10, // above the terminal's own layers
  sessionsMenu: 20,
  headerMenu: 25,
  taskPanel: 26, // full screen, in the phone layout
  selectText: 27, // fills the window, over the Terminal and its page's bar
  phoneDialog: 28, // above the Task panel, from which dialogs are opened
  quickCapture: 30,
}
