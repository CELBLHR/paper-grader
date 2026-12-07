import type { ThemeConfig } from 'antd';

/** 设计语言：纸张 + 墨色 + 一个克制的信号蓝。数据密集但不要“后台模板味”。 */
export const FONT_SANS =
  '"Segoe UI Variable Text", "Segoe UI", -apple-system, "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif';
export const FONT_MONO = '"Cascadia Mono", "JetBrains Mono", Consolas, ui-monospace, monospace';

export const theme: ThemeConfig = {
  token: {
    colorPrimary: '#2B54D9',
    colorInfo: '#2B54D9',
    colorSuccess: '#0E7B55',
    colorWarning: '#B45309',
    colorError: '#B42318',
    colorText: '#14171C',
    colorTextSecondary: '#5B6472',
    colorTextTertiary: '#8A919C',
    colorTextQuaternary: '#AEB4BD',
    colorBorder: '#E2E5EA',
    colorBorderSecondary: '#ECEEF2',
    colorBgLayout: '#F4F5F7',
    colorBgContainer: '#FFFFFF',
    colorFillAlter: '#F7F8FA',
    borderRadius: 8,
    borderRadiusLG: 12,
    borderRadiusSM: 6,
    controlHeight: 36,
    fontFamily: FONT_SANS,
    fontSize: 14,
    lineHeight: 1.6,
    boxShadow: '0 1px 2px rgba(16, 24, 40, 0.04)',
    boxShadowSecondary: '0 8px 28px rgba(16, 24, 40, 0.10)',
  },
  components: {
    Button: {
      fontWeight: 500,
      primaryShadow: 'none',
      defaultShadow: 'none',
      dangerShadow: 'none',
      paddingInline: 15,
    },
    Card: {
      paddingLG: 24,
    },
    Table: {
      headerBg: '#FAFBFC',
      headerColor: '#6B7280',
      headerSplitColor: 'transparent',
      rowHoverBg: '#F7F9FE',
      borderColor: '#EFF1F4',
      cellPaddingBlock: 12,
      cellPaddingInline: 14,
      fontSize: 13,
      footerBg: 'transparent',
    },
    Input: { paddingBlock: 7 },
    InputNumber: { paddingBlock: 7 },
    Select: { optionSelectedBg: '#EEF2FE' },
    Segmented: { itemSelectedBg: '#FFFFFF', itemSelectedColor: '#14171C', trackBg: '#EFF1F4' },
    Modal: { borderRadiusLG: 14 },
    Tooltip: { colorBgSpotlight: '#232A36', borderRadius: 6 },
    Progress: { defaultColor: '#2B54D9' },
    Alert: { borderRadiusLG: 10 },
    Dropdown: { borderRadiusLG: 10 },
    Popover: { borderRadiusLG: 10 },
  },
};
