import { useEffect, useState } from 'react';

import { apiClient } from '../api/client';

export function ServerStatus() {
  const [reachable, setReachable] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    void apiClient.GET('/api/v1/health')
      .then(response => {
        if (active) setReachable(response.data?.reachable === true);
      })
      .catch(() => {
        if (active) setReachable(false);
      });
    return () => { active = false; };
  }, []);

  return <p role="status" aria-live="polite" className="server-status">
    {reachable === null ? 'Server wird geprüft…' : reachable ? 'Server erreichbar' : 'Server nicht erreichbar'}
  </p>;
}
