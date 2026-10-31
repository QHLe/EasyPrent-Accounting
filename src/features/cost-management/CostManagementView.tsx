import { useEffect, useState } from 'react';

import { ExpensesView } from '../expenses';
import { MeteringView } from '../metering';
import { AnnualCostsView } from '../annual-costs/AnnualCostsView';

type CostTab = 'expenses' | 'metering' | 'annual-costs';

function tabFromHash(): CostTab {
  try {
    const tab = decodeURIComponent(window.location.hash.slice(1));
    return tab === 'metering' || tab === 'annual-costs' ? tab : 'expenses';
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
      <button className={`button ${activeTab === 'annual-costs' ? '' : 'button-outline'}`}
        type="button" role="tab" aria-selected={activeTab === 'annual-costs'}
        onClick={() => selectTab('annual-costs')}>Jahreskosten</button>
    </div>
    {activeTab === 'expenses' ? <ExpensesView /> : activeTab === 'metering' ? <MeteringView /> : <AnnualCostsView />}
  </div>;
}
