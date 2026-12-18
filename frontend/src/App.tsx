import { useEffect } from 'react'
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
import { useAppStore } from './stores/app'

/** 应用根：先拉启动信息，再进入带侧栏的主界面。登录在侧栏按需进行。 */
export function App() {
  const booting = useAppStore((state) => state.booting)
  const loadBootstrap = useAppStore((state) => state.loadBootstrap)

  useEffect(() => {
    void loadBootstrap()
  }, [loadBootstrap])

  if (booting) return null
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
