export default {
  page: (sample) => `/runs/${sample.runs['Rename and archive lists']}`,
  size: { width: 1190, height: 640 },
  ready: ['Retry from build'],
  clip: '.run-page',
}
