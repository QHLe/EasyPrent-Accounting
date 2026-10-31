import { useEffect, useState } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';
import type { RentalTarget } from '../asset-registry/targetOptions';

type Assets = components['schemas']['AssetListResponse'];
type Overview = components['schemas']['YearlyCostsResponse'];
type BookingWrite = components['schemas']['CostBookingWrite'];
type Expense = components['schemas']['ExpenseResponse'];

export function useAnnualCosts(year: number, target: RentalTarget | null) {
  const objectType = target?.object_type;
  const objectId = target?.object_id;
  const [assets, setAssets] = useState<Assets | null>(null);
  const [nkExpenses, setNkExpenses] = useState<Expense[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let cancelled = false;
    void Promise.all([apiClient.GET('/api/v1/assets'), apiClient.GET('/api/v1/expenses')]).then(([assetResult, expenseResult]) => {
      if (!cancelled) {
        if (assetResult.data) setAssets(assetResult.data);
        if (expenseResult.data) setNkExpenses(expenseResult.data.expenses);
      }
    }).catch((cause: unknown) => {
      if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setOverview(null);
    if (!objectType || !objectId || !Number.isInteger(year) || year < 1900 || year > 9998) return;
    setLoading(true);
    setError(null);
    void apiClient.GET('/api/v1/yearly-costs', {
      params: { query: { year, object_type: objectType, object_id: objectId } },
    }).then(result => {
      if (!cancelled && result.data) setOverview(result.data);
    }).catch((cause: unknown) => {
      if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [year, objectType, objectId, revision]);

  const refresh = () => setRevision(value => value + 1);
  const create = async (body: BookingWrite) => {
    await apiClient.POST('/api/v1/cost-bookings', { body });
    refresh();
  };
  const update = async (id: number, body: BookingWrite) => {
    await apiClient.PUT('/api/v1/cost-bookings/{booking_id}', { params: { path: { booking_id: id } }, body });
    refresh();
  };
  const completeDate = async (expenseId: number, bookingDate: string) => {
    await apiClient.PATCH('/api/v1/expenses/{expense_id}/booking-date', {
      params: { path: { expense_id: expenseId } }, body: { booking_date: bookingDate },
    });
    refresh();
  };
  return { assets, nkExpenses, overview, error, loading, create, update, completeDate, refresh };
}
