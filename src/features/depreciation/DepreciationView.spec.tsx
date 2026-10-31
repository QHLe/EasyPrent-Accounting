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

import { AppShell } from '../../app/AppShell';
import { DepreciationView } from './DepreciationView';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('DepreciationView direct targets', () => {
  let container: HTMLDivElement;
  let root: Root;
  let submitted: unknown;

  beforeEach(() => {
    submitted = undefined;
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
      } else if (request.method === 'POST') {
        submitted = await request.json();
        data = asset;
      } else if (path === '/api/v1/depreciation/assets') {
        data = submitted ? [asset] : [];
      } else if (path.startsWith('/api/v1/depreciation/schedule/')) {
        data = { year: 2026, total: submitted ? '600.00' : '0.00', rows: [] };
      } else { data = { reachable: true }; }
      return Response.json(data, { status: request.method === 'POST' ? 201 : 200 });
    });
    container = document.createElement('div'); document.body.append(container); root = createRoot(container);
  });

  afterEach(() => { act(() => root.unmount()); container.remove(); });

  function input(label: string): HTMLInputElement {
    const field = Array.from(container.querySelectorAll('label')).find(item => item.textContent?.startsWith(label))?.querySelector('input');
    if (!field) throw new Error(`Missing field ${label}`);
    return field;
  }

  function fill(label: string, value: string) {
    const field = input(label);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(field, value);
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }

  it('creates an automatically depreciated asset directly for a unit', async () => {
    await act(async () => { root.render(<AppShell sections={[{ id: 'depreciation', label: 'Abschreibungen', content: <DepreciationView /> }]} />); });
    await act(async () => {
      Array.from(container.querySelectorAll('button')).find(button => button.textContent === 'AfA-Objekt erfassen')?.click();
    });
    act(() => {
      const target = Array.from(container.querySelectorAll('label')).find(label => label.textContent?.startsWith('Zielobjekt'))?.querySelector('select');
      if (!target) throw new Error('Missing direct target selection');
      expect(target.options.length).toBe(5);
      target.value = 'unit:7'; target.dispatchEvent(new Event('change', { bubbles: true }));
      fill('Objektname', 'Einbauküche'); fill('Anschaffungskosten', '6000.00');
      fill('Nutzungsdauer', '10'); fill('Inbetriebnahme', '2026-01-01');
    });
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(submitted).toEqual({ object_type: 'unit', object_id: 7, asset_name: 'Einbauküche', acquisition_cost: '6000.00',
      building_share_percent: '100', useful_life_years: 10, placed_in_service: '2026-01-01' });
    expect(container.textContent).toContain('Einbauküche');
    expect(container.textContent).toContain('Wohnung: Wohnung 7');
  });
});
