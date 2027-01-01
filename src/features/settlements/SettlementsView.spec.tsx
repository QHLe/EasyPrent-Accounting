import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { SettlementsView } from './SettlementsView';

const clear = vi.fn();
const findRun = vi.fn(async () => false);

vi.mock('./useSettlements', () => ({
  useSettlements: () => ({
    assets: {
      properties: [{ id: 1, name: 'Anlage A', is_archived: false }],
      units: [],
    },
    settlement: null,
    overview: null,
    loading: false,
    error: null,
    clear,
    findRun,
  }),
}));
vi.mock('../../app/AppShell', () => ({
  useGlobalMessages: () => ({ showMessage: vi.fn() }),
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

describe('settlement form errors', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    act(() => root.render(<SettlementsView />));
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    clear.mockClear();
    findRun.mockClear();
  });

  const nextYear = new Date().getFullYear() + 1;

  it.each([
    ['Objekt', 'select', 'property:1'],
    ['Von', 'input', `${nextYear}-02-01`],
    ['Bis', 'input', `${nextYear}-11-30`],
    ['Abrechnungsjahr', 'input', String(nextYear)],
  ])('clears an old run lookup error when %s changes', async (label, tag, value) => {
    const field = Array.from(container.querySelectorAll<HTMLLabelElement>('label'))
      .find(item => item.textContent?.startsWith('Objekt'))?.querySelector('select');
    expect(field).not.toBeNull();
    act(() => {
      if (!field) return;
      field.value = 'property:1';
      field.dispatchEvent(new Event('change', { bubbles: true }));
    });
    const button = Array.from(container.querySelectorAll('button'))
      .find(item => item.textContent === 'Lauf öffnen');
    await act(async () => {
      button?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      await Promise.resolve();
    });
    expect(container.textContent).toContain('Für dieses Jahr wurde noch kein Abrechnungslauf erstellt.');

    const changedField = Array.from(container.querySelectorAll<HTMLLabelElement>('label'))
      .find(item => item.textContent?.startsWith(label))?.querySelector<HTMLInputElement | HTMLSelectElement>(tag);
    expect(changedField).not.toBeNull();
    act(() => {
      if (!changedField) return;
      if (changedField instanceof HTMLInputElement) {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(changedField, value);
        changedField.dispatchEvent(new Event('input', { bubbles: true }));
      } else {
        changedField.value = value;
        changedField.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    expect(container.textContent).not.toContain('Für dieses Jahr wurde noch kein Abrechnungslauf erstellt.');
    expect(clear).toHaveBeenCalled();
  });
});
