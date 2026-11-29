import type { ThemeConfig } from 'antd'

export const finScopeTheme: ThemeConfig = {
  token: {
    colorPrimary: '#4f63f6',
    colorInfo: '#4f63f6',
    colorSuccess: '#19a974',
    colorWarning: '#d99016',
    colorError: '#df4b62',
    colorText: '#11233f',
    colorTextSecondary: '#60708b',
    colorBgLayout: '#f3f6fb',
    colorBgContainer: '#ffffff',
    colorBorderSecondary: '#e0e7f0',
    borderRadius: 8,
    fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
  },
  components: {
    Button: { borderRadius: 7, controlHeight: 36, fontWeight: 600 },
    Card: { borderRadiusLG: 8 },
    Table: { headerBg: '#f8faff', headerColor: '#52617b' },
    Layout: { siderBg: '#111e36', headerBg: '#f3f6fb', bodyBg: '#f3f6fb' },
  },
}
