import starlight from '@astrojs/starlight'
import { defineConfig } from 'astro/config'
import { codeTheme } from './src/styles/code-theme.mjs'

const REPOSITORY = 'https://github.com/razorblade23/cdeck'

// Add a page's slug to its group as you add the page. A group with no page yet is left out.
const sidebar = [
  { label: 'Start here', items: [{ label: 'Overview', link: '/' }] },
  { label: 'Sessions', items: [] },
  { label: 'Workflows', items: [] },
  {
    label: 'Steps',
    // The groups of the Workflow schema (`x-groups`).
    items: [
      { label: 'Work', items: [] },
      { label: 'Decide', items: ['steps/gate'] },
      { label: 'Record', items: [] },
      { label: 'Child Tasks', items: [] },
      { label: 'Ship', items: [] },
    ],
  },
  { label: 'Tutorial', items: [] },
]

const withPages = (entries) =>
  entries
    .map((entry) => (entry.items ? { ...entry, items: withPages(entry.items) } : entry))
    .filter((entry) => !entry.items || entry.items.length > 0)

export default defineConfig({
  site: 'https://razorblade23.github.io',
  base: '/cdeck',
  trailingSlash: 'always',
  devToolbar: { enabled: false },
  integrations: [
    starlight({
      title: 'cdeck',
      logo: { src: './src/assets/logo.svg', alt: '' },
      favicon: '/favicon.svg',
      social: [{ icon: 'github', label: 'GitHub', href: REPOSITORY }],
      editLink: { baseUrl: `${REPOSITORY}/edit/main/website/` },
      customCss: ['./src/styles/theme.css'],
      // Dark only: both overrides keep the site from ever turning light.
      components: {
        ThemeProvider: './src/components/ThemeProvider.astro',
        ThemeSelect: './src/components/ThemeSelect.astro',
      },
      head: [{ tag: 'meta', attrs: { name: 'color-scheme', content: 'dark' } }],
      expressiveCode: {
        themes: [codeTheme],
        styleOverrides: {
          borderRadius: '10px',
          borderColor: '#373c63',
          codeBackground: '#0b0d1a',
          codeFontFamily: "ui-monospace, 'SFMono-Regular', 'Cascadia Code', Menlo, Consolas, monospace",
          uiFontFamily: "system-ui, 'Segoe UI', Roboto, sans-serif",
          frames: {
            shadowColor: 'transparent',
            editorTabBarBackground: '#161930',
            editorTabBarBorderBottomColor: '#373c63',
            editorActiveTabBackground: '#0b0d1a',
            editorActiveTabIndicatorTopColor: '#8b5cf6',
            terminalBackground: '#0b0d1a',
            terminalTitlebarBackground: '#161930',
            terminalTitlebarBorderBottomColor: '#373c63',
          },
        },
      },
      sidebar: withPages(sidebar),
    }),
  ],
})
