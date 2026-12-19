import { AppShell, type ShellSection } from './app/AppShell';
import { ActivityLogView } from './features/activity-log';
import { AssetRegistryView } from './features/asset-registry';
import { DashboardView } from './features/dashboard';
import { DepreciationView } from './features/depreciation';
import { CostManagementView } from './features/cost-management/CostManagementView';
import { SettingsView } from './features/settings';
import { SettlementsView } from './features/settlements';
import { TenancyView } from './features/tenancy';

const sections: readonly ShellSection[] = [
  { id: 'overview', label: 'Übersicht', content: <DashboardView /> },
  { id: 'asset-registry', label: 'Objektverwaltung', content: <AssetRegistryView /> },
  { id: 'expenses', label: 'Kostenverwaltung', aliases: ['metering', 'annual-costs'], content: <CostManagementView /> },
  { id: 'tenancy', label: 'Mieterverwaltung', content: <TenancyView /> },
  { id: 'settlements', label: 'Abrechnungen', content: <SettlementsView /> },
  { id: 'depreciation', label: 'Abschreibungen', content: <DepreciationView /> },
  { id: 'activity-log', label: 'Verlauf', aliases: ['history', 'log'], content: <ActivityLogView /> },
  { id: 'settings', label: 'Einstellungen', content: <SettingsView /> },
];

export function App() {
  return <AppShell sections={sections} initialSectionId="overview" />;
}
