import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AppProviders } from './app/AppProviders'
import { resetChartPreferencesFromUrl } from './app/resetChartPreferences'
import 'antd/dist/reset.css'
import './styles/tokens.css'
import './styles/globals.css'
import './features/research/attentionRating.css'
import './components/charts/stockKlineMetrics.css'

resetChartPreferencesFromUrl()

createRoot(document.getElementById('root')!).render(
  <StrictMode><AppProviders><BrowserRouter><App /></BrowserRouter></AppProviders></StrictMode>,
)
