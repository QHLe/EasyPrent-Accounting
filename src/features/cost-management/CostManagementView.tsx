import { useEffect, useState } from 'react';

import { ExpensesView } from '../expenses';
import { MeteringView } from '../metering';

type CostTab = 'expenses' | 'metering';

function tabFromHash(): CostTab {
  try {
    return decodeURIComponent(window.location.hash.slice(1)) === 'metering'
      ? 'metering'
      : 'expenses';
  } catch {
    return 'expenses';
  }
}

export function CostManagementView() {
  const [activeTab, setActiveTab] = useState<CostTab>(tabFromHash);

  useEffect(() => {
    const followLocation = () => setActiveTab(tabFromHash());
    window.addEventListener('hashchange', followLocation);
    window.addEventListener('popstate', followLocation);
    return () => {
      window.removeEventListener('hashchange', followLocation);
      window.removeEventListener('popstate', followLocation);
    };
  }, []);

  const selectTab = (tab: CostTab) => {
    setActiveTab(tab);
    const nextHash = `#${tab}`;
    if (window.location.hash !== nextHash) window.location.hash = nextHash;
  };

  return <div>
    <div className="tabs" role="tablist" aria-label="Kostenverwaltung">
      <button className={`button ${activeTab === 'expenses' ? '' : 'button-outline'}`}
        type="button" role="tab" aria-selected={activeTab === 'expenses'}
        onClick={() => selectTab('expenses')}>Kosten</button>
      <button className={`button ${activeTab === 'metering' ? '' : 'button-outline'}`}
        type="button" role="tab" aria-selected={activeTab === 'metering'}
        onClick={() => selectTab('metering')}>Zähler</button>
    </div>
    {activeTab === 'expenses' ? <ExpensesView /> : <MeteringView />}
  </div>;
}
