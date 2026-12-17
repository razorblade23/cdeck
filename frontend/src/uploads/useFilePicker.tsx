import { useRef } from 'react'

/**
 * The device's file picker, which takes several files of any type. `open` shows it, and `input`
 * must be rendered for that. `onFiles` is given what was chosen, unless that is nothing.
 */
export function useFilePicker(onFiles: (files: File[]) => void) {
  const picker = useRef<HTMLInputElement>(null)
  const input = (
    <input
      ref={picker}
      type="file"
      multiple
      hidden
      onChange={(event) => {
        const files = Array.from(event.target.files ?? [])
        event.target.value = '' // or choosing the same files again would change nothing
        if (files.length > 0) onFiles(files)
      }}
    />
  )
  return { open: () => picker.current?.click(), input }
}
