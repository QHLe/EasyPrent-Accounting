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

import { AnnualCostsView } from './AnnualCostsView';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('AnnualCostsView', () => {
  let container: HTMLDivElement;
  let root: Root;
  let saved: unknown;

  beforeEach(() => {
    saved = undefined;
    transport.mockReset();
    transport.mockImplementation(async input => {
      const request = input instanceof Request ? input : new Request(input);
      const url = new URL(request.url);
      let data: unknown;
      if (url.pathname === '/api/v1/assets') {
        data = { organizations: [], properties: [{ id: 1, name: 'Haus A', is_archived: false }],
          buildings: [{ id: 2, name: 'Gebäude B', property_id: 1 }],
          units: [{ id: 7, label: 'Wohnung 7', building_id: 2 }], rooms: [{ id: 8, label: 'Zimmer 8', unit_id: 7 }] };
      } else if (url.pathname === '/api/v1/expenses') {
        data = { expenses: [{ id: 9, label: 'Versicherung', charge_type: 'monthly', is_archived: false }], expense_categories: [] };
      } else if (request.method === 'POST') {
        saved = await request.json();
        data = { id: 1, object_type: 'property', object_id: 1, label: 'Reparatur', booking_date: '2026-01-15', amount: '1000.00', is_recoverable: false };
      } else {
        data = { year: 2026, object_type: 'property', object_id: 1, recoverable_total: '0.00', non_recoverable_total: saved ? '1000.00' : '0.00', positions: [] };
      }
      return Response.json(data, { status: request.method === 'POST' ? 201 : 200 });
    });
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  function field(label: string): HTMLInputElement {
    const input = Array.from(container.querySelectorAll('label'))
      .find(item => item.textContent?.startsWith(label))?.querySelector('input');
    if (!input) throw new Error(`Missing field ${label}`);
    return input;
  }

  function fill(input: HTMLInputElement, value: string) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }

  it('captures an actual invoice and refreshes the separate annual totals', async () => {
    await act(async () => { root.render(<AnnualCostsView />); });
    await act(async () => {
      Array.from(container.querySelectorAll('button')).find(button => button.textContent === 'Kostenbuchung erfassen')?.click();
    });
    act(() => {
      fill(field('Bezeichnung'), 'Reparatur');
      fill(field('Buchungsdatum'), '2026-01-15');
      fill(field('Betrag'), '1000.00');
    });
    await act(async () => {
      container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    expect(saved).toEqual({ object_type: 'property', object_id: 1, label: 'Reparatur', booking_date: '2026-01-15', amount: '1000.00', is_recoverable: false });
    expect(container.textContent).toContain('Nicht umlagefähige Kosten: 1000.00 €');
    expect(container.textContent).toContain('Umlagefähige Kosten: 0.00 €');
  });

  it('allows a recoverable invoice to reference an existing NK position', async () => {
    await act(async () => { root.render(<AnnualCostsView />); });
    await act(async () => {
      Array.from(container.querySelectorAll('button')).find(button => button.textContent === 'Kostenbuchung erfassen')?.click();
    });
    act(() => {
      fill(field('Bezeichnung'), 'Reparatur');
      fill(field('Buchungsdatum'), '2026-01-15');
      fill(field('Betrag'), '1000.00');
      const recoverable = Array.from(container.querySelectorAll('label')).find(item => item.textContent?.startsWith('Umlagefähigkeit'))?.querySelector('select');
      if (!recoverable) throw new Error('Missing recoverability field');
      recoverable.value = 'yes';
      recoverable.dispatchEvent(new Event('change', { bubbles: true }));
    });
    act(() => {
      const reference = Array.from(container.querySelectorAll('label')).find(item => item.textContent?.startsWith('NK-Kostenposition'))?.querySelector('select');
      if (!reference) throw new Error('Missing NK reference field');
      reference.value = '9';
      reference.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await act(async () => {
      container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    expect(saved).toEqual({ object_type: 'property', object_id: 1, label: 'Reparatur', booking_date: '2026-01-15', amount: '1000.00', is_recoverable: true, expense_id: 9 });
  });
  it('selects a subordinate object and records a booking directly on it', async () => {
    await act(async () => { root.render(<AnnualCostsView />); });
    await act(async () => {
      const target = Array.from(container.querySelectorAll('label')).find(item => item.textContent?.startsWith('Zielobjekt'))?.querySelector('select');
      if (!target) throw new Error('Missing object selection');
      expect(Array.from(target.options).map(option => option.textContent)).toEqual(expect.arrayContaining([
        'Anlage: Haus A', 'Gebäude: Gebäude B', 'Wohnung: Wohnung 7', 'Zimmer: Zimmer 8',
      ]));
      target.value = 'unit:7';
      target.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await act(async () => {
      Array.from(container.querySelectorAll('button')).find(button => button.textContent === 'Kostenbuchung erfassen')?.click();
    });
    act(() => {
      fill(field('Bezeichnung'), 'Reparatur');
      fill(field('Buchungsdatum'), '2026-01-15');
      fill(field('Betrag'), '1000.00');
    });
    await act(async () => {
      container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });
    expect(saved).toEqual({ object_type: 'unit', object_id: 7, label: 'Reparatur', booking_date: '2026-01-15', amount: '1000.00', is_recoverable: false });
  });
});
