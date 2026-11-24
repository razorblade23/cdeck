import { useQuery } from '@tanstack/react-query'
import { apiGet } from './api/client'
import type { paths } from './api/schema'

type Health = paths['/api/health']['get']['responses'][200]['content']['application/json']

export default function App() {
  const health = useQuery({
    queryKey: ['health'],
    queryFn: () => apiGet<Health>('/health'),
  })

  return (
    <main style={{ padding: '2rem' }}>
      <h1>cdeck</h1>
      <p>
        Backend:{' '}
        {health.isPending ? 'checking…' : health.isError ? 'unreachable' : health.data.status}
      </p>
    </main>
  )
}
