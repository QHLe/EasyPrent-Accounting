import { useState, useCallback, useEffect } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';

type TenancyResponse = components['schemas']['TenancyResponse'];
type TenantWrite = components['schemas']['TenantWrite'];
type LeaseWrite = components['schemas']['LeaseWrite'];

export function useTenancy() {
  const [tenancy, setTenancy] = useState<TenancyResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  const fetchTenancy = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const res = await apiClient.GET('/api/v1/tenancy');
      if (res.data) setTenancy(res.data);
    } catch (cause) {
      setError(cause instanceof Error ? cause : new Error(String(cause)));
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchTenancy();
  }, [fetchTenancy]);

  const mutate = async (request: Promise<unknown>) => {
    await request;
    await fetchTenancy();
  };

  const createTenant = (data: TenantWrite) => mutate(
    apiClient.POST('/api/v1/tenants', { body: data })
  );
  const updateTenant = (id: number, data: TenantWrite) => mutate(
    apiClient.PUT('/api/v1/tenants/{tenant_id}', { params: { path: { tenant_id: id } }, body: data })
  );
  const deleteTenant = (id: number) => mutate(
    apiClient.DELETE('/api/v1/tenants/{tenant_id}', { params: { path: { tenant_id: id } } })
  );

  const createLease = (data: LeaseWrite) => mutate(
    apiClient.POST('/api/v1/leases', { body: data })
  );
  const updateLease = (id: number, data: LeaseWrite) => mutate(
    apiClient.PUT('/api/v1/leases/{lease_id}', { params: { path: { lease_id: id } }, body: data })
  );
  const deleteLease = (id: number) => mutate(
    apiClient.DELETE('/api/v1/leases/{lease_id}', { params: { path: { lease_id: id } } })
  );

  return {
    tenancy,
    isLoading,
    error,
    refresh: fetchTenancy,
    createTenant, updateTenant, deleteTenant,
    createLease, updateLease, deleteLease
  };
}
