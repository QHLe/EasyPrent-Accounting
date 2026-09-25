import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

import { AppShell } from '../../app/AppShell';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';
import { LinkedDocumentsPanel } from './LinkedDocumentsPanel';

vi.mock('../../api/client', () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn(), DELETE: vi.fn() },
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

type Document = components['schemas']['DocumentResponse'];

function linkedDocument(id: number, filename: string): Document {
  return {
    id,
    filename,
    content_type: 'application/pdf',
    content_size: 17,
    paperless_document_id: String(7000 + id),
    paperless_task_id: null,
    paperless_reference_url: `https://paperless.example.test/documents/${7000 + id}/details/`,
    upload_status: 'paperless_linked',
    upload_error: null,
    created_at: '2026-09-24T00:00:00Z',
    expense_id: 1,
  };
}

describe('linked documents', () => {
  let container: HTMLDivElement;
  let root: Root;
  const get = apiClient.GET as unknown as Mock;
  const post = apiClient.POST as unknown as Mock;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') {
        return { data: { show_delete_actions: true } };
      }
      return { data: { documents: [linkedDocument(1, 'existing.pdf')] } };
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    vi.resetAllMocks();
    container.remove();
  });

  async function renderPanel() {
    await act(async () => {
      root.render(<AppShell sections={[{
        id: 'documents',
        label: 'Dokumente',
        content: <LinkedDocumentsPanel ownerType="expenses" ownerId={1} />,
      }]} />);
      await Promise.resolve();
    });
  }

  it('opens a Paperless document through the EasyPrent document route', async () => {
    await renderPanel();

    expect(container.querySelector<HTMLAnchorElement>('.document-list li a')?.getAttribute('href'))
      .toBe('/api/v1/expenses/1/documents/1/download');
  });

  it('does not offer an opening link while a Paperless upload is queued', async () => {
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') {
        return { data: { show_delete_actions: true } };
      }
      return { data: { documents: [{
        ...linkedDocument(3, 'queued.pdf'),
        paperless_document_id: null,
        paperless_task_id: 'task-3',
        paperless_reference_url: null,
        upload_status: 'paperless_queued',
      }] } };
    });
    await renderPanel();

    expect(container.querySelector('.document-list li a')).toBeNull();
    expect(container.querySelector('.document-list li')?.textContent).toContain('Wird in Paperless verarbeitet');
  });

  it('refreshes a queued upload until its Paperless document can be opened', async () => {
    vi.useFakeTimers();
    let documentReads = 0;
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') {
        return { data: { show_delete_actions: true } };
      }
      if (path !== '/api/v1/{owner_type}/{owner_id}/documents') {
        return { data: {} };
      }
      documentReads += 1;
      return { data: { documents: [{
        ...linkedDocument(3, 'queued.pdf'),
        ...(documentReads === 1 ? {
          paperless_document_id: null,
          paperless_task_id: 'task-3',
          paperless_reference_url: null,
          upload_status: 'paperless_queued',
        } : {}),
      }] } };
    });
    try {
      await renderPanel();
      expect(container.querySelector('.document-list li a')).toBeNull();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(5000);
      });

      expect(container.querySelector<HTMLAnchorElement>('.document-list li a')?.getAttribute('href'))
        .toBe('/api/v1/expenses/1/documents/3/download');
      expect(documentReads).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows why a Paperless task failed without offering a broken link', async () => {
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') {
        return { data: { show_delete_actions: true } };
      }
      return { data: { documents: [{
        ...linkedDocument(3, 'failed.pdf'),
        paperless_document_id: null,
        paperless_task_id: 'task-3',
        paperless_reference_url: null,
        upload_status: 'paperless_error',
        upload_error: 'OCR failed',
      }] } };
    });
    await renderPanel();

    expect(container.querySelector('.document-list li a')).toBeNull();
    expect(container.querySelector('.document-list li')?.textContent).toContain('OCR failed');
  });

  it('keeps existing documents visible after linking another document', async () => {
    post.mockResolvedValue({ data: { documents: [linkedDocument(2, 'new.pdf')] } });
    await renderPanel();
    const input = container.querySelector<HTMLInputElement>('input[placeholder="Paperless ID"]');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, '7002');
      input?.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      input?.closest('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      await Promise.resolve();
    });

    expect(Array.from(container.querySelectorAll('.document-list li a'), link => link.textContent)).toEqual([
      'existing.pdf', 'new.pdf',
    ]);
  });

  it('keeps a new document when an older background poll finishes afterwards', async () => {
    vi.useFakeTimers();
    const queued: Document = {
      ...linkedDocument(1, 'queued.pdf'),
      paperless_document_id: null,
      paperless_task_id: 'task-1',
      paperless_reference_url: null,
      upload_status: 'paperless_queued',
    };
    let documentReads = 0;
    let resolvePoll: ((value: { data: { documents: Document[] } }) => void) | undefined;
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') {
        return { data: { show_delete_actions: true } };
      }
      if (path !== '/api/v1/{owner_type}/{owner_id}/documents') return { data: {} };
      documentReads += 1;
      if (documentReads === 2) {
        return new Promise(resolve => { resolvePoll = resolve; });
      }
      return { data: { documents: [queued] } };
    });
    post.mockResolvedValue({ data: { documents: [linkedDocument(2, 'new.pdf')] } });
    try {
      await renderPanel();
      act(() => vi.advanceTimersByTime(5000));
      expect(documentReads).toBe(2);
      const input = container.querySelector<HTMLInputElement>('input[placeholder="Paperless ID"]');
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, '7002');
        input?.dispatchEvent(new Event('input', { bubbles: true }));
      });
      await act(async () => {
        input?.closest('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
        await Promise.resolve();
      });
      expect(container.textContent).toContain('new.pdf');

      await act(async () => {
        resolvePoll?.({ data: { documents: [queued] } });
        await Promise.resolve();
      });

      expect(container.textContent).toContain('new.pdf');
      expect(container.querySelectorAll('.document-list li')).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not duplicate a document when a poll sees it before the POST reply', async () => {
    vi.useFakeTimers();
    const queued: Document = {
      ...linkedDocument(1, 'queued.pdf'),
      paperless_document_id: null,
      paperless_task_id: 'task-1',
      paperless_reference_url: null,
      upload_status: 'paperless_queued',
    };
    const created = linkedDocument(2, 'new.pdf');
    let reads = 0;
    let resolvePost: ((value: { data: { documents: Document[] } }) => void) | undefined;
    get.mockImplementation(async (path: string) => {
      if (path === '/api/v1/settings/application') return { data: { show_delete_actions: true } };
      reads += 1;
      return { data: { documents: reads === 1 ? [queued] : [queued, created] } };
    });
    post.mockImplementation(() => new Promise(resolve => { resolvePost = resolve; }));
    try {
      await renderPanel();
      const input = container.querySelector<HTMLInputElement>('input[placeholder="Paperless ID"]');
      act(() => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, '7002');
        input?.dispatchEvent(new Event('input', { bubbles: true }));
      });
      await act(async () => {
        input?.closest('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
        await Promise.resolve();
      });
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
      expect(container.querySelectorAll('.document-list li')).toHaveLength(2);

      await act(async () => {
        resolvePost?.({ data: { documents: [created] } });
        await Promise.resolve();
      });
      expect(container.querySelectorAll('.document-list li')).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });

});
