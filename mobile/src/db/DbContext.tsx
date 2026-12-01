import { createContext, useContext } from 'react';

import { useSampleData } from '../data/sample';
import type { Db } from './types';

/** The app's local database, once open; null before then (and in tests that don't need one). */
export const DbContext = createContext<Db | null>(null);

/**
 * The database a screen or provider may read and write: the runner's. While sample data
 * shows there is none, so nothing the sample shows is cached, queued or remembered on the
 * phone, under the keys a runner's own data uses or any other.
 */
export function useDb(): Db | null {
  const db = useContext(DbContext);
  return useSampleData() ? null : db;
}
