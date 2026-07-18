/**
 * API primitives shared by more than one frontend domain contract.
 *
 * This module deliberately contains data shapes only. Runtime request handling
 * belongs in `lib/api.ts`, while display formatting belongs in `lib/presentation.ts`.
 */
export type IsoDateTime = string;

export interface PaginatedResponse<T> {
  items: T[];
  next_cursor: string | null;
}
