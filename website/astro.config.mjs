import { existsSync } from 'node:fs'
import starlight from '@astrojs/starlight'
import { defineConfig } from 'astro/config'
import { codeTheme } from './src/styles/code-theme.mjs'

const REPOSITORY = 'https://github.com/razorblade23/cdeck'

// Every planned page. One that isn't written yet is left out, and so is a group with no page.
const sidebar = [
  { label: 'Start here', items: ['index', 'get-started', 'how-it-fits-together'] },
  {
    label: 'Sessions',
    items: [
      'sessions/start',
      'sessions/terminal',
      'sessions/focus-view',
      'sessions/parallel',
      'sessions/task-command',
    ],
  },
  {
    label: 'Workflows',
    items: [
      'workflows/file',
      'workflows/shipped',
      'workflows/grants',
      'workflows/run',
      'workflows/review',
      'workflows/update-copies',
      'workflows/questions',
      'workflows/failed-run',
      'workflows/triage',
      'workflows/tracks',
      'workflows/connecting-steps',
      'workflows/parent-task',
      'workflows/breakdown',
    ],
  },
  {
    label: 'Steps',
    // The groups of the Workflow schema (`x-groups`).
    items: [
      { label: 'Work', items: ['steps/agent', 'steps/model'] },
      { label: 'Decide', items: ['steps/condition', 'steps/gate', 'steps/repeat'] },
      { label: 'Record', items: ['steps/task', 'steps/issue', 'steps/notify'] },
      { label: 'Child Tasks', items: ['steps/delegate', 'steps/join', 'steps/combine'] },
      { label: 'Ship', items: ['steps/merge'] },
    ],
  },
  { label: 'Tutorial', items: ['tutorial'] },
  {
    label: 'Use it every day',
    items: ['intake', 'merging', 'notifications', 'phone', 'settings', 'troubleshooting'],
  },
]

const pages = new URL('./src/content/docs/', import.meta.url)
const written = (slug) => ['.mdx', '.md'].some((end) => existsSync(new URL(slug + end, pages)))

const withPages = (entries) =>
  entries
    .map((entry) => (entry.items ? { ...entry, items: withPages(entry.items) } : entry))
    .filter((entry) => (entry.items ? entry.items.length > 0 : written(entry)))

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
