import { useEffect, useState } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';

type Assets = components['schemas']['AssetListResponse'];
type Overview = components['schemas']['YearlyCostsResponse'];
type BookingWrite = components['schemas']['CostBookingWrite'];

export function useAnnualCosts(year: number, propertyId: number | null) {
  const [assets, setAssets] = useState<Assets | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let cancelled = false;
    void apiClient.GET('/api/v1/assets').then(result => {
      if (!cancelled && result.data) setAssets(result.data);
    }).catch((cause: unknown) => {
      if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setOverview(null);
    if (!propertyId || !Number.isInteger(year) || year < 1900 || year > 9998) return;
    setLoading(true);
    setError(null);
    void apiClient.GET('/api/v1/yearly-costs', {
      params: { query: { year, object_type: 'property', object_id: propertyId } },
    }).then(result => {
      if (!cancelled && result.data) setOverview(result.data);
    }).catch((cause: unknown) => {
      if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [year, propertyId, revision]);

  const refresh = () => setRevision(value => value + 1);
  const create = async (body: BookingWrite) => {
    await apiClient.POST('/api/v1/cost-bookings', { body });
    refresh();
  };
  return { assets, overview, error, loading, create, refresh };
}
