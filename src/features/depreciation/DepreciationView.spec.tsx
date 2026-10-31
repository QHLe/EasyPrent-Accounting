import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const transport = vi.hoisted(() => {
  const NativeRequest = globalThis.Request;
  vi.stubGlobal('Request', class extends NativeRequest {
    constructor(input: RequestInfo | URL, init?: RequestInit) {
      super(typeof input === 'string' ? new URL(input, window.location.origin) : input, init);
    }
  });
  const fetch = vi.fn<typeof globalThis.fetch>();
  vi.stubGlobal('fetch', fetch);
  return fetch;
});

import { DepreciationView } from './DepreciationView';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('DepreciationView direct targets', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    transport.mockReset();
    transport.mockImplementation(async input => {
      const request = input instanceof Request ? input : new Request(input);
      const path = new URL(request.url).pathname;
      const asset = { id: 1, property_id: null, object_type: 'unit', object_id: 7,
        asset_name: 'Einbauküche', acquisition_cost: '6000.00', building_share_percent: '100', useful_life_years: 10, placed_in_service: '2026-01-01' };
      let data: unknown;
      if (path === '/api/v1/assets') {
        data = { organizations: [], properties: [{ id: 1, name: 'Anlage' }], buildings: [{ id: 2, name: 'Haus' }],
          units: [{ id: 7, label: 'Wohnung 7' }], rooms: [{ id: 8, label: 'Zimmer 8' }] };
      } else if (path === '/api/v1/depreciation/assets') {
        data = [asset];
      } else if (path.startsWith('/api/v1/depreciation/schedule/')) {
        data = { year: 2026, total: '600.00', rows: [{ id: 1, asset_name: 'Einbauküche', depreciable_basis: '6000.00', months_in_year: 12, yearly_depreciation: '600.00' }] };
      } else { data = { reachable: true }; }
      return Response.json(data);
    });
    container = document.createElement('div'); document.body.append(container); root = createRoot(container);
  });

  afterEach(() => { act(() => root.unmount()); container.remove(); });

  it('shows existing assets and their schedule without a separate creation entry', async () => {
    await act(async () => { root.render(<DepreciationView />); });
    expect(container.textContent).not.toContain('AfA-Objekt erfassen');
    expect(container.querySelector('form')).toBeNull();
    expect(container.textContent).toContain('Einbauküche');
    expect(container.textContent).toContain('Wohnung: Wohnung 7');
    expect(container.textContent).toContain('Gesamt-AfA: 600.00 €');
  });
});
