// Not a test: the schema the rename tests read, shared.
import { readFileSync } from 'node:fs'
import type { KindSchema } from './kindChoices.ts'
import { namingFields } from './stepRename.ts'

/** The Workflow schema as the backend ships it, which /api/workflow-schema serves; for tests. */
export const SCHEMA = JSON.parse(
  readFileSync(new URL('../../../backend/src/cdeck/workflows/schema.json', import.meta.url), 'utf8'),
) as KindSchema

/** The fields that name a Step, as the schema marks them. */
export const NAMING = namingFields(SCHEMA)
