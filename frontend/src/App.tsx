import { Navigate, Route, Routes } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { DeviceEditorPage } from './features/devices/DeviceEditorPage'
import { DeviceListPage } from './features/devices/DeviceListPage'
import { MonitoringPage } from './features/monitoring/MonitoringPage'
import { OverviewPage } from './features/overview/OverviewPage'
import { CollectionPage } from './features/collection/CollectionPage'
import { SettingsPage } from './features/settings/SettingsPage'
import { TemplatesPage } from './features/templates/TemplatesPage'
import { WorkflowEditorPage } from './features/workflows/WorkflowEditorPage'
import { WorkflowListPage } from './features/workflows/WorkflowListPage'

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/devices" replace />} />
        <Route path="devices" element={<DeviceListPage />} />
        <Route path="devices/:id" element={<DeviceEditorPage />} />
        <Route path="workflows" element={<WorkflowListPage />} />
        <Route path="workflows/:id" element={<WorkflowEditorPage />} />
        <Route path="monitoring" element={<MonitoringPage />} />
        <Route path="monitoring/:session" element={<MonitoringPage />} />
        <Route path="templates" element={<TemplatesPage />} />
        <Route path="overview" element={<OverviewPage />} />
        <Route path="collection" element={<CollectionPage />} />
        <Route path="settings/:section?" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/devices" replace />} />
      </Route>
    </Routes>
  )
}
