// The colours of code in cdeck's own rendered markdown (--code-* in frontend/src/index.css).
const colour = (scope, foreground) => ({ scope, settings: { foreground } })

export const codeTheme = {
  name: 'midnight-violet',
  type: 'dark',
  colors: { 'editor.background': '#0b0d1a', 'editor.foreground': '#e8e9f6' },
  tokenColors: [
    colour(['comment', 'punctuation.definition.comment'], '#8b90b5'),
    colour(['keyword', 'storage'], '#c4a7fa'),
    colour(['string', 'punctuation.definition.string'], '#86efac'),
    colour(['constant.numeric', 'constant.language'], '#fdba74'),
    colour(['entity.name', 'entity.name.tag', 'support.function'], '#8fb8ff'),
    colour(['support.type', 'support.class', 'entity.name.type'], '#67e8f9'),
    colour(['variable'], '#f9a8d4'),
    colour(['meta.preprocessor', 'punctuation'], '#a7a9c4'),
    colour(['markup.inserted'], '#34d399'),
    colour(['markup.deleted'], '#fb7185'),
  ],
}
