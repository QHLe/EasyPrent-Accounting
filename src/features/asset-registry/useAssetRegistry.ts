import { useState, useCallback, useEffect } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';

type AssetListResponse = components['schemas']['AssetListResponse'];
type PropertyWrite = components['schemas']['PropertyWrite'];
type BuildingWrite = components['schemas']['BuildingWrite'];
type UnitWrite = components['schemas']['UnitWrite'];
type RoomWrite = components['schemas']['RoomWrite'];
type OrganizationWrite = components['schemas']['OrganizationWrite'];

export function useAssetRegistry() {
  const [assets, setAssets] = useState<AssetListResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  const fetchAssets = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await apiClient.GET('/api/v1/assets');
      if (response.data) setAssets(response.data);
    } catch (cause) {
      setError(cause instanceof Error ? cause : new Error(String(cause)));
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchAssets();
  }, [fetchAssets]);

  const mutate = async (request: Promise<unknown>) => {
    await request;
    await fetchAssets();
  };

  const createOrganization = async (data: OrganizationWrite) => {
    const response = await apiClient.POST('/api/v1/organizations', { body: data });
    if (!response.data) throw new Error('Organisation konnte nicht erstellt werden.');
    await fetchAssets();
    return response.data;
  };

  const createProperty = (data: PropertyWrite) => mutate(apiClient.POST('/api/v1/properties', { body: data }));
  const updateProperty = (id: number, data: PropertyWrite) => mutate(apiClient.PUT('/api/v1/properties/{property_id}', { params: { path: { property_id: id } }, body: data }));
  const archiveProperty = (id: number) => mutate(apiClient.POST('/api/v1/properties/{property_id}/archive', { params: { path: { property_id: id } } }));
  const deleteProperty = (id: number) => mutate(apiClient.DELETE('/api/v1/properties/{property_id}', { params: { path: { property_id: id } } }));

  const createBuilding = (data: BuildingWrite) => mutate(apiClient.POST('/api/v1/buildings', { body: data }));
  const updateBuilding = (id: number, data: BuildingWrite) => mutate(apiClient.PUT('/api/v1/buildings/{building_id}', { params: { path: { building_id: id } }, body: data }));
  const archiveBuilding = (id: number) => mutate(apiClient.POST('/api/v1/buildings/{building_id}/archive', { params: { path: { building_id: id } } }));
  const deleteBuilding = (id: number) => mutate(apiClient.DELETE('/api/v1/buildings/{building_id}', { params: { path: { building_id: id } } }));

  const createUnit = (data: UnitWrite) => mutate(apiClient.POST('/api/v1/units', { body: data }));
  const updateUnit = (id: number, data: UnitWrite) => mutate(apiClient.PUT('/api/v1/units/{unit_id}', { params: { path: { unit_id: id } }, body: data }));
  const archiveUnit = (id: number) => mutate(apiClient.POST('/api/v1/units/{unit_id}/archive', { params: { path: { unit_id: id } } }));
  const deleteUnit = (id: number) => mutate(apiClient.DELETE('/api/v1/units/{unit_id}', { params: { path: { unit_id: id } } }));

  const createRoom = (data: RoomWrite) => mutate(apiClient.POST('/api/v1/rooms', { body: data }));
  const updateRoom = (id: number, data: RoomWrite) => mutate(apiClient.PUT('/api/v1/rooms/{room_id}', { params: { path: { room_id: id } }, body: data }));
  const archiveRoom = (id: number) => mutate(apiClient.POST('/api/v1/rooms/{room_id}/archive', { params: { path: { room_id: id } } }));
  const deleteRoom = (id: number) => mutate(apiClient.DELETE('/api/v1/rooms/{room_id}', { params: { path: { room_id: id } } }));

  const restoreAsset = (type: 'property' | 'building' | 'unit' | 'room', id: number) => {
    switch (type) {
      case 'property':
        return mutate(apiClient.POST('/api/v1/properties/{property_id}/restore', { params: { path: { property_id: id } } }));
      case 'building':
        return mutate(apiClient.POST('/api/v1/buildings/{building_id}/restore', { params: { path: { building_id: id } } }));
      case 'unit':
        return mutate(apiClient.POST('/api/v1/units/{unit_id}/restore', { params: { path: { unit_id: id } } }));
      case 'room':
        return mutate(apiClient.POST('/api/v1/rooms/{room_id}/restore', { params: { path: { room_id: id } } }));
    }
  };

  return {
    assets,
    isLoading,
    error,
    refresh: fetchAssets,
    createOrganization,
    createProperty, updateProperty, archiveProperty, deleteProperty,
    createBuilding, updateBuilding, archiveBuilding, deleteBuilding,
    createUnit, updateUnit, archiveUnit, deleteUnit,
    createRoom, updateRoom, archiveRoom, deleteRoom,
    restoreAsset,
  };
}
