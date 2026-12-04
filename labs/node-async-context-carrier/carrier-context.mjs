import { AsyncLocalStorage } from 'node:async_hooks';

export function requestScope() {
  const storage = new AsyncLocalStorage();
  return {
    run: (id, action) => storage.run(Object.freeze({ id }), action),
    requestId: () => storage.getStore()?.id,
  };
}
