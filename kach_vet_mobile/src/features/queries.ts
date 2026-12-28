import { QueryClient, useInfiniteQuery, useQuery } from '@tanstack/react-query';

import type { Page } from '../api/types';
import { read } from '../store/outbox';

// reads fall back to the phone's copy themselves, so queries run with or without a connection
export const queryClient = new QueryClient({
  defaultOptions: { queries: { networkMode: 'always', retry: 0, staleTime: 30000 } },
});

export const refreshAll = () => queryClient.invalidateQueries();

export function useApi<T>(path: string, enabled = true) {
  return useQuery({ queryKey: [path], queryFn: () => read<T>(path), enabled });
}

/** Cursor pages; `path` may already carry a query string. */
export function usePaged<T>(path: string) {
  const query = useInfiniteQuery({
    queryKey: ['paged', path],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => read<Page<T>>(pageParam ? `${path}${path.includes('?') ? '&' : '?'}cursor=${pageParam}` : path),
    getNextPageParam: (last) => last.next_cursor,
  });
  return {
    ...query,
    items: query.data?.pages.flatMap((p) => p.items) ?? [],
    more: () => {
      if (query.hasNextPage && !query.isFetchingNextPage) query.fetchNextPage();
    },
  };
}
