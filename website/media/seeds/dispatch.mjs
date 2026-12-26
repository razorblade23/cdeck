// The text of the Task whose Dispatch sheet workflows/run shows.
export default async function ({ call, tasks }) {
  await call('PATCH', `tasks/${tasks['Sort the shopping list by aisle']}`, {
    body: 'The list is in the order things were added, so we walk back and forth in the shop.\n\nGroup it by aisle: vegetables first, frozen food last.',
  })
}
