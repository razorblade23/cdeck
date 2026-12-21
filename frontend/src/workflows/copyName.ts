/**
 * The file name filled in for a copy made for one Project: the file's id, then the Project's name
 * in lower case with each run of characters a file name may not have made one `-`.
 */
export function copyName(id: string, project: string): string {
  const part = project
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, '-')
    .replace(/^-+|-+$/g, '')
  return `${id}-${part || 'copy'}`
}
