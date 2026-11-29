import { Component, type ReactNode } from 'react'
import { DataState } from '../../components/ui/DataState'

interface Props { children: ReactNode }
interface State { failed: boolean }

export class WorkbenchErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }
  static getDerivedStateFromError(): State { return { failed: true } }
  componentDidCatch() { /* Keep provider/cache details out of the browser UI. */ }
  render() {
    if (this.state.failed) return <DataState title="工作台暂时无法显示" detail="该股票的本地缓存未被修改；请刷新页面后重试。" tone="error" />
    return this.props.children
  }
}
