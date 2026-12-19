import { useCallback, useEffect, useState } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';

export type ActivityLogEntry = components['schemas']['ActivityLogEntryResponse'];
export type ActivityLogResponse = components['schemas']['ActivityLogResponse'];

export function useActivityLog(initialLimit = '') {
  const [data, setData] = useState<ActivityLogResponse | null>(null);
  const [limitParam, setLimitParam] = useState(initialLimit);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (nextLimit?: string) => {
    const effective = (nextLimit !== undefined ? nextLimit : limitParam).trim();
    if (nextLimit !== undefined) {
      setLimitParam(effective);
    }
    setIsLoading(true);
    setError(null);
    try {
      const response = await apiClient.GET('/api/v1/activity-log', {
        params: {
          query: effective ? { limit: effective } : {},
        },
      });
      if (response.data) {
        setData(response.data);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setIsLoading(false);
    }
  }, [limitParam]);

  useEffect(() => {
    void load(initialLimit);
  }, [initialLimit]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    entries: data?.entries ?? [],
    totalCount: data?.total_count ?? 0,
    returnedCount: data?.returned_count ?? 0,
    appliedLimit: data?.limit ?? null,
    limitParam,
    isLoading,
    error,
    load,
    refresh: () => load(limitParam),
  };
}
