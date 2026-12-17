import { Navigate, Route, Routes } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { MonitoringPage } from './features/monitoring/MonitoringPage'
import { PlaceholderPage } from './features/PlaceholderPage'
import { SettingsPage } from './features/settings/SettingsPage'

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/devices" replace />} />
        <Route path="devices" element={<PlaceholderPage title="设备接入" />} />
        <Route path="devices/:id" element={<PlaceholderPage title="设备接入" />} />
        <Route path="workflows" element={<PlaceholderPage title="工作流" />} />
        <Route path="workflows/:id" element={<PlaceholderPage title="工作流" />} />
        <Route path="monitoring" element={<MonitoringPage />} />
        <Route path="monitoring/:session" element={<MonitoringPage />} />
        <Route path="templates" element={<PlaceholderPage title="模板/平台" />} />
        <Route path="overview" element={<PlaceholderPage title="运行概览" />} />
        <Route path="collection" element={<PlaceholderPage title="数据采集" />} />
        <Route path="settings/:section?" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/devices" replace />} />
      </Route>
    </Routes>
  )
}
