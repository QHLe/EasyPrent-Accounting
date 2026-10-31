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

vi.mock('echarts', () => ({ init: () => ({ setOption() {}, resize() {}, dispose() {} }) }));

import { AppShell } from '../../app/AppShell';
import { ExpensesView } from './ExpensesView';

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('Gemeinsame Kostenerfassung', () => {
  let container: HTMLDivElement;
  let root: Root;
  let writes: { path: string; body: unknown }[];
  let rejectWrite: boolean;

  beforeEach(() => {
    window.history.replaceState(null, '', '/');
    writes = [];
    rejectWrite = false;
    transport.mockReset();
    transport.mockImplementation(async input => {
      const request = input instanceof Request ? input : new Request(input);
      const path = new URL(request.url).pathname;
      if (request.method === 'POST') {
        const body: unknown = await request.json();
        writes.push({ path, body });
        if (rejectWrite) return Response.json({ error: { code: 'validation_error', reason: 'Speichern fehlgeschlagen.' } }, { status: 422 });
        return Response.json({ id: 1 }, { status: 201 });
      }
      if (path === '/api/v1/assets') return Response.json({
        organizations: [], properties: [{ id: 1, name: 'Haus A', is_archived: false }],
        buildings: [], units: [{ id: 7, label: 'Wohnung 7', is_archived: false }], rooms: [],
      });
      if (path === '/api/v1/expenses') return Response.json({ expenses: [], expense_categories: [] });
      if (path === '/api/v1/metering') return Response.json({ meters: [] });
      if (path === '/api/v1/expenses/development') return Response.json({ year: 2026, total_amount: '0.00', categories: [], months: [] });
      return Response.json({});
    });
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(() => { act(() => root.unmount()); container.remove(); });

  async function openEntry() {
    await act(async () => { root.render(<AppShell sections={[{ id: 'expenses', label: 'Kostenverwaltung', content: <ExpensesView /> }]} />); });
    act(() => { Array.from(container.querySelectorAll('button')).find(button => button.textContent === 'Kosten erfassen')?.click(); });
  }

  function field(label: string) {
    const element = Array.from(container.querySelectorAll('label'))
      .find(item => item.textContent?.startsWith(label) && (label === 'Kostentyp' || item.closest('form')))?.querySelector('input, select');
    if (!(element instanceof HTMLInputElement || element instanceof HTMLSelectElement)) throw new Error(`Missing field ${label}`);
    return element;
  }

  function fill(label: string, value: string) {
    const element = field(label);
    const prototype = element instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(prototype, 'value')?.set?.call(element, value);
    element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
  }

  it('erfasst nicht umlagefähige Kosten mit dem Rechnungsdatum als Buchungsdatum', async () => {
    await openEntry();
    act(() => { fill('Kostentyp', 'non_recoverable'); });
    act(() => {
      fill('Zielobjekt', 'unit:7'); fill('Bezeichnung', 'Reparatur');
      fill('Rechnungsdatum', '2025-12-31'); fill('Betrag', '420.50');
    });
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(writes).toEqual([{ path: '/api/v1/cost-bookings', body: {
      object_type: 'unit', object_id: 7, label: 'Reparatur', booking_date: '2025-12-31', amount: '420.50', is_recoverable: false,
    } }]);
    expect(container.textContent).toContain('Nicht umlagefähige Kosten erfasst.');
    expect(container.querySelector('a[href="#annual-costs"]')?.textContent).toContain('Jahreskosten');
  });

  it('legt einen separaten AfA-Posten mit ausdrücklich eingegebener Nutzungsdauer an', async () => {
    await openEntry();
    act(() => { fill('Kostentyp', 'depreciation'); });
    const duration = field('Nutzungsdauer');
    expect(duration.required).toBe(true);
    expect(duration.value).toBe('');
    act(() => {
      fill('Zielobjekt', 'unit:7'); fill('Objektname', 'Einbauküche');
      fill('Anschaffungskosten', '6000.00'); fill('Nutzungsdauer', '5');
      fill('Inbetriebnahme', '2026-06-15');
    });
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(writes).toEqual([{ path: '/api/v1/depreciation/assets', body: {
      object_type: 'unit', object_id: 7, asset_name: 'Einbauküche', acquisition_cost: '6000.00',
      building_share_percent: '100', useful_life_years: 5, placed_in_service: '2026-06-15',
    } }]);
    expect(container.textContent).toContain('AfA-Posten erfasst.');
    expect(container.querySelector('a[href="#depreciation"]')?.textContent).toContain('Abschreibungen');
  });

  it('bietet alle Kostentypen an und erfasst umlagefähige Kosten mit ihren NK-Abrechnungsfeldern', async () => {
    await openEntry();
    const kind = field('Kostentyp');
    expect(kind.textContent).toContain('AfA-Kosten');
    expect(kind.textContent).toContain('Umlagefähige Kosten');
    expect(kind.textContent).toContain('Nicht umlagefähige Kosten');
    expect(kind.value).toBe('recoverable');
    act(() => {
      fill('Zielobjekt', 'unit:7'); fill('Kostenart', 'Versicherung');
      fill('Bezeichnung', 'Gebäudeversicherung'); fill('Empfänger', 'Versicherer');
      fill('Wert', '300.00'); fill('Buchungsdatum', '2026-01-15');
      fill('Verteilerschlüssel', 'area'); fill('Abrechnungsart', 'one_time');
    });
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(writes).toEqual([{ path: '/api/v1/expenses', body: expect.objectContaining({
      object_type: 'unit', object_id: 7, expense_category: 'Versicherung', label: 'Gebäudeversicherung',
      beneficiary_name: 'Versicherer', amount: '300.00', booking_date: '2026-01-15',
      allocation_method: 'area', charge_type: 'one_time',
    }) }]);
    expect(container.textContent).toContain('Umlagefähige Kosten erfasst.');
  });

  it('erhält bei einem Speicherfehler die Eingaben und erlaubt eine erneute Buchung', async () => {
    rejectWrite = true;
    await openEntry();
    act(() => { fill('Kostentyp', 'non_recoverable'); });
    act(() => {
      fill('Zielobjekt', 'unit:7'); fill('Bezeichnung', 'Reparatur');
      fill('Rechnungsdatum', '2026-03-20'); fill('Betrag', '125.00');
    });
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(container.querySelector('[role="alert"]')?.textContent).toContain('Speichern fehlgeschlagen.');
    expect(field('Bezeichnung').value).toBe('Reparatur');
    expect(field('Rechnungsdatum').value).toBe('2026-03-20');
    expect(field('Betrag').value).toBe('125.00');
    rejectWrite = false;
    await act(async () => { container.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    expect(container.textContent).toContain('Nicht umlagefähige Kosten erfasst.');
  });
});
