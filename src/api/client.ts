import createClient from 'openapi-fetch';
import type { components, paths } from './schema';

export const apiClient = createClient<paths>({ baseUrl: '/' });

type ApiErrorResponse = components['schemas']['ErrorResponse'];
type ApiError = ApiErrorResponse['error'];

export class TransportError extends Error {
  public code: string;
  public reason: string;

  constructor(errorDetail: ApiError) {
    super(errorDetail.reason);
    this.name = 'TransportError';
    this.code = errorDetail.code;
    this.reason = errorDetail.reason;
  }
}

function isApiErrorResponse(value: unknown): value is ApiErrorResponse {
  if (typeof value !== 'object' || value === null || !('error' in value)) return false;
  const detail = value.error;
  return typeof detail === 'object' && detail !== null
    && 'code' in detail && typeof detail.code === 'string'
    && 'reason' in detail && typeof detail.reason === 'string';
}

/** Handles errors and unifies them into a TransportError. */
export function handleApiError(errorResponse?: unknown): never {
  if (isApiErrorResponse(errorResponse) && errorResponse.error.code) {
    throw new TransportError(errorResponse.error);
  }
  throw new TransportError({ code: 'unknown_error', reason: 'An unknown network error occurred.' });
}

apiClient.use({
  async onResponse({ response }) {
    if (!response.ok) {
      let data: unknown;
      try {
        data = await response.clone().json();
      } catch {
        // Fallback for non-JSON errors
      }
      handleApiError(data);
    }
  }
});
