/** The `zIndex` of what can lie over a Terminal. Each is above those before it. */
export const LAYERS = {
  terminalNotice: 10, // above the terminal's own layers
  sessionsMenu: 20,
  headerMenu: 25,
  selectText: 27, // fills the window, over the Terminal and its page's bar
  quickCapture: 30,
}
