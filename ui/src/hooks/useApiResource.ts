import { type DependencyList, useEffect, useState } from "react";

type AsyncState<T> = {
  isLoading: boolean;
  isRefreshing: boolean;
  data: T | null;
  error: string | null;
};

type UseApiResourceOptions = {
  keepPreviousData?: boolean;
  cacheKey?: string;
  cacheTtlMs?: number;
};

type CacheEntry = {
  timestampMs: number;
  data: unknown;
};

const responseCache = new Map<string, CacheEntry>();

export function clearApiResourceCache(): void {
  responseCache.clear();
}

const DEFAULT_CACHE_TTL_MS = 12000;

export function useApiResource<T>(
  loader: () => Promise<T>,
  deps: DependencyList,
  options: UseApiResourceOptions = {},
): AsyncState<T> {
  const keepPreviousData = options.keepPreviousData ?? false;
  const cacheKey = options.cacheKey ?? null;
  const cacheTtlMs =
    typeof options.cacheTtlMs === "number" && options.cacheTtlMs > 0
      ? options.cacheTtlMs
      : DEFAULT_CACHE_TTL_MS;
  const [state, setState] = useState<AsyncState<T>>({
    isLoading: true,
    isRefreshing: false,
    data: null,
    error: null,
  });

  useEffect(() => {
    if (cacheKey) {
      const cacheEntry = responseCache.get(cacheKey);
      const isFresh =
        cacheEntry !== undefined && Date.now() - cacheEntry.timestampMs <= cacheTtlMs;
      if (isFresh) {
        setState({
          isLoading: false,
          isRefreshing: false,
          data: cacheEntry.data as T,
          error: null,
        });
        return;
      }
    }

    let active = true;
    setState((previous) => {
      if (keepPreviousData && previous.data !== null) {
        return {
          isLoading: true,
          isRefreshing: true,
          data: previous.data,
          error: null,
        };
      }
      return { isLoading: true, isRefreshing: false, data: null, error: null };
    });
    loader()
      .then((data) => {
        if (!active) return;
        if (cacheKey) {
          responseCache.set(cacheKey, {
            timestampMs: Date.now(),
            data,
          });
        }
        setState({ isLoading: false, isRefreshing: false, data, error: null });
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message = error instanceof Error ? error.message : "Unknown API error";
        setState((previous) => ({
          isLoading: false,
          isRefreshing: false,
          data: keepPreviousData ? previous.data : null,
          error: message,
        }));
      });
    return () => {
      active = false;
    };
  }, [cacheKey, cacheTtlMs, keepPreviousData, ...deps]);

  return state;
}
