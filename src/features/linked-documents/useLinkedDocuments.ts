import { useState, useCallback, useEffect, useRef } from 'react';
import { apiClient } from '../../api/client';
import type { components } from '../../api/schema';

type DocumentResponse = components['schemas']['DocumentResponse'];
export type DocumentWrite = components['schemas']['DocumentWrite'];

export type OwnerType = 'expenses' | 'tenants' | 'leases';

export function useLinkedDocuments(ownerType: OwnerType, ownerId: number) {
  const [documents, setDocuments] = useState<DocumentResponse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);
  const pollInProgress = useRef(false);
  const latestFetch = useRef(0);
  const mutationVersion = useRef(0);

  const fetchDocuments = useCallback(async (silent = false) => {
    const requestId = ++latestFetch.current;
    const versionAtStart = mutationVersion.current;
    if (!silent) {
      setIsLoading(true);
      setError(null);
    }
    try {
      const res = await apiClient.GET(`/api/v1/{owner_type}/{owner_id}/documents`, {
        params: { path: { owner_type: ownerType, owner_id: ownerId } }
      });
      if (res.data?.documents && requestId === latestFetch.current && versionAtStart === mutationVersion.current) {
        setDocuments(res.data.documents);
      }
    } catch (err) {
      if (!silent && requestId === latestFetch.current) {
        setError(err instanceof Error ? err : new Error(String(err)));
      }
    } finally {
      if (!silent) setIsLoading(false);
    }
  }, [ownerType, ownerId]);

  useEffect(() => {
    void fetchDocuments();
  }, [fetchDocuments]);

  const hasQueuedTasks = documents.some(
    document => document.upload_status === 'paperless_queued' && !!document.paperless_task_id
  );
  useEffect(() => {
    if (!hasQueuedTasks) return;
    const timer = window.setInterval(() => {
      if (pollInProgress.current) return;
      pollInProgress.current = true;
      void fetchDocuments(true).finally(() => { pollInProgress.current = false; });
    }, 5000);
    return () => window.clearInterval(timer);
  }, [fetchDocuments, hasQueuedTasks]);

  const addDocuments = async (docs: DocumentWrite[]) => {
    const res = await apiClient.POST(`/api/v1/{owner_type}/{owner_id}/documents`, {
      params: { path: { owner_type: ownerType, owner_id: ownerId } },
      body: { documents: docs }
    });
    // POST returns only the newly created documents.
    const created = res.data?.documents;
    if (created) {
      mutationVersion.current += 1;
      setDocuments(previous => {
        const existingIds = new Set(previous.map(document => document.id));
        return [...previous, ...created.filter(document => !existingIds.has(document.id))];
      });
    }
    return res;
  };

  const deleteDocument = async (documentId: number) => {
    const res = await apiClient.DELETE(`/api/v1/{owner_type}/{owner_id}/documents/{document_id}`, {
      params: { path: { owner_type: ownerType, owner_id: ownerId, document_id: documentId } }
    });
    if (res.data?.deleted) {
      mutationVersion.current += 1;
      setDocuments(prev => prev.filter(d => d.id !== documentId));
    }
    return res;
  };

  const downloadDocumentUrl = (documentId: number) => {
    return `/api/v1/${ownerType}/${ownerId}/documents/${documentId}/download`;
  };

  return {
    documents,
    isLoading,
    error,
    refresh: fetchDocuments,
    addDocuments,
    deleteDocument,
    downloadDocumentUrl
  };
}
