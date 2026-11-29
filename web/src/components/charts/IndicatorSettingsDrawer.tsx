import { Button, Drawer, Form, InputNumber, Space } from 'antd'

import { defaultIndicatorParameters, useChartPreferenceStore } from './chartPreferenceStore'

type FormValues = {
  ma5: number; ma20: number; ma60: number; ema1: number; ema2: number; ema3: number; ema4: number; ema5: number; ema6: number; ema7: number; ema8: number; bollPeriod: number; bollMultiplier: number
  macdFast: number; macdSlow: number; macdSignal: number; kdjPeriod: number; kdjK: number; kdjD: number
}

export function IndicatorSettingsDrawer({ tsCode, open, onClose }: { tsCode: string; open: boolean; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>()
  const update = useChartPreferenceStore((state) => state.update)
  const preferences = useChartPreferenceStore((state) => state.preferences[tsCode] ?? defaultIndicatorParameters)
  const values: FormValues = {
    ma5: preferences.ma[0], ma20: preferences.ma[1], ma60: preferences.ma[2], ema1: preferences.ema[0], ema2: preferences.ema[1], ema3: preferences.ema[2], ema4: preferences.ema[3], ema5: preferences.ema[4], ema6: preferences.ema[5], ema7: preferences.ema[6], ema8: preferences.ema[7], bollPeriod: preferences.boll.period, bollMultiplier: preferences.boll.multiplier,
    macdFast: preferences.macd.fast, macdSlow: preferences.macd.slow, macdSignal: preferences.macd.signal,
    kdjPeriod: preferences.kdj.period, kdjK: preferences.kdj.kSmooth, kdjD: preferences.kdj.dSmooth,
  }
  const apply = (next: FormValues) => {
    update(tsCode, {
      ma: [next.ma5, next.ma20, next.ma60], ema: [next.ema1, next.ema2, next.ema3, next.ema4, next.ema5, next.ema6, next.ema7, next.ema8], boll: { period: next.bollPeriod, multiplier: next.bollMultiplier },
      macd: { fast: next.macdFast, slow: next.macdSlow, signal: next.macdSignal },
      kdj: { period: next.kdjPeriod, kSmooth: next.kdjK, dSmooth: next.kdjD },
    })
    onClose()
  }
  return <Drawer title="指标参数" open={open} onClose={onClose} size="default" destroyOnClose>
    <Form form={form} layout="vertical" initialValues={values} onFinish={apply}>
      <Form.Item label="MA" required><Space>{(['ma5', 'ma20', 'ma60'] as const).map((name) => <Form.Item key={name} name={name} noStyle rules={[{ required: true }]}><InputNumber aria-label={name} min={2} max={250} precision={0} /></Form.Item>)}</Space></Form.Item>
      <Form.Item label="EMA" required><Space wrap>{(['ema1', 'ema2', 'ema3', 'ema4', 'ema5', 'ema6', 'ema7', 'ema8'] as const).map((name) => <Form.Item key={name} name={name} noStyle rules={[{ required: true }]}><InputNumber aria-label={name} min={2} max={500} precision={0} /></Form.Item>)}</Space></Form.Item>
      <Form.Item label="BOLL（周期 / 倍数）" required><Space><Form.Item name="bollPeriod" noStyle rules={[{ required: true }]}><InputNumber aria-label="bollPeriod" min={2} max={250} precision={0} /></Form.Item><Form.Item name="bollMultiplier" noStyle rules={[{ required: true }]}><InputNumber aria-label="bollMultiplier" min={0.5} max={5} step={0.1} /></Form.Item></Space></Form.Item>
      <Form.Item label="MACD（快线 / 慢线 / 信号）" required><Space>{(['macdFast', 'macdSlow', 'macdSignal'] as const).map((name) => <Form.Item key={name} name={name} noStyle rules={[{ required: true }]}><InputNumber aria-label={name} min={2} max={250} precision={0} /></Form.Item>)}</Space></Form.Item>
      <Form.Item label="KDJ（周期 / K 平滑 / D 平滑）" required><Space>{(['kdjPeriod', 'kdjK', 'kdjD'] as const).map((name) => <Form.Item key={name} name={name} noStyle rules={[{ required: true }]}><InputNumber aria-label={name} min={1} max={100} precision={0} /></Form.Item>)}</Space></Form.Item>
      <Space><Button onClick={() => form.setFieldsValue({ ma5: 5, ma20: 20, ma60: 60, ema1: 8, ema2: 13, ema3: 21, ema4: 55, ema5: 144, ema6: 169, ema7: 288, ema8: 338, bollPeriod: 20, bollMultiplier: 2, macdFast: 12, macdSlow: 26, macdSignal: 9, kdjPeriod: 9, kdjK: 3, kdjD: 3 })}>恢复默认</Button><Button type="primary" htmlType="submit">保存参数</Button></Space>
    </Form>
  </Drawer>
}
