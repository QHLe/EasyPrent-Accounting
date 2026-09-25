import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { components } from '../../api/schema';
import { ExpenseForm } from './ExpenseForm';

type Assets = components['schemas']['AssetListResponse'];
type Expense = components['schemas']['ExpenseResponse'];

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('ExpenseForm', () => {
  let root: Root | null = null;
  let container: HTMLDivElement | null = null;

  afterEach(() => {
    if (root) act(() => root?.unmount());
    container?.remove();
    root = null;
    container = null;
  });

  it('reopens a one-day total as a period cost without a booking date', async () => {
    const assets: Assets = {
      organizations: [],
      properties: [{ id: 1, organization_id: 1, name: 'Haus', street: 'Straße', city: 'Ort', postal_code: '12345', is_archived: false, building_count: 0, unit_count: 0, room_count: 0, expense_count: 1 }],
      buildings: [],
      units: [],
      rooms: [],
    };
    const initial: Expense = {
      id: 10, object_type: 'property', object_id: 1,
      expense_category: 'Versicherung', beneficiary_name: 'Firma', label: 'Versicherung',
      amount: '14.00', allocation_method: 'area', charge_type: 'one_time',
      recurrence: 'one_time', booking_date: null,
      period_start: '2025-02-01', period_end: '2025-02-01',
      is_open_ended: false, is_archived: false,
    };
    const onSave = vi.fn().mockResolvedValue(undefined);
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);

    await act(async () => {
      root?.render(<ExpenseForm initial={initial} assets={assets} meters={[]} onSave={onSave} onCancel={vi.fn()} />);
    });

    const chargeLabel = Array.from(container.querySelectorAll('label')).find(label => label.textContent?.startsWith('Abrechnungsart'));
    const chargeSelect = chargeLabel?.querySelector('select');
    expect(chargeSelect?.value).toBe('total');
    expect(container.textContent).not.toContain('Buchungsdatum');

    await act(async () => {
      container?.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      await Promise.resolve();
    });
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({
      charge_type: 'total', booking_date: null,
      period_start: '2025-02-01', period_end: '2025-02-01',
    }));
  });
});
