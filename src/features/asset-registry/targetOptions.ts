import type { components } from '../../api/schema';

export type RentalTarget = Pick<components['schemas']['CostBookingWrite'], 'object_type' | 'object_id'>;
export type TargetOption = RentalTarget & { value: string; label: string };

export function targetOptions(assets: components['schemas']['AssetListResponse'] | null): TargetOption[] {
  if (!assets) return [];
  return [
    ...assets.properties.map(item => ({ object_type: 'property' as const, object_id: item.id, value: `property:${item.id}`, label: `Anlage: ${item.name}` })),
    ...assets.buildings.map(item => ({ object_type: 'building' as const, object_id: item.id, value: `building:${item.id}`, label: `Gebäude: ${item.name}` })),
    ...assets.units.map(item => ({ object_type: 'unit' as const, object_id: item.id, value: `unit:${item.id}`, label: `Wohnung: ${item.label}` })),
    ...assets.rooms.map(item => ({ object_type: 'room' as const, object_id: item.id, value: `room:${item.id}`, label: `Zimmer: ${item.label}` })),
  ];
}
