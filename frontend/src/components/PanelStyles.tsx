import { createGlobalStyle } from 'antd-style';

// ProLayout supplies the active Ant Design tokens, including the dark algorithm.
const PanelStyles = createGlobalStyle`
  body {
    background: ${({ theme }) => theme.colorBgLayout};
  }
  .ant-pro-layout {
    --panel-accent: color-mix(in srgb, ${({ theme }) =>
      theme.colorPrimary} 60%, ${({ theme }) => theme.colorText});
  }
  .ant-pro-setting-drawer-handle {
    display: none !important;
  }
  .ant-pro-layout .ant-pro-layout-bg-list {
    background: ${({ theme }) => theme.colorBgLayout};
  }
  .ant-pro-layout .ant-layout-header.ant-pro-layout-header,
  .ant-pro-layout .ant-layout-sider.ant-pro-sider {
    background: ${({ theme }) => theme.colorBgContainer};
  }
  .ant-pro-layout .ant-menu-item-selected {
    color: var(--panel-accent);
    background: ${({ theme }) => theme.colorPrimaryBg};
    font-weight: 600;
  }
  .ant-pro-sider .ant-menu-item,
  .ant-pro-sider .ant-menu-submenu-title {
    margin-block: 4px;
    font-weight: 500;
  }
  .ant-pro-global-header-logo-mix {
    width: 184px;
    flex-shrink: 0;
  }
  .ant-pro-global-header .account-switcher {
    width: 220px;
    max-width: 100%;
  }
  .ant-pro-global-header .account-switcher .ant-select-prefix {
    color: ${({ theme }) => theme.colorTextSecondary};
    font-size: 18px;
  }
  .ant-pro-global-header .ant-tag {
    margin: 0;
  }
  .ant-pro-layout .ant-tag {
    font-weight: 500;
    color: color-mix(in srgb, currentColor 65%, ${({ theme }) => theme.colorText});
  }
  .ant-pro-global-header .compact-indicator {
    display: none;
  }
  .ant-pro-global-header .profile-menu {
    background: transparent;
    color: ${({ theme }) => theme.colorText};
    border: 0;
    font: inherit;
    line-height: 1.5;
    cursor: pointer;
    padding: 8px;
    border-radius: ${({ theme }) => theme.borderRadius}px;
  }
  .profile-menu > div {
    display: flex;
    align-items: center;
  }
  .profile-menu .ant-avatar {
    color: var(--panel-accent);
    background: ${({ theme }) => theme.colorPrimaryBg};
  }
  .profile-menu .account-name {
    display: block;
    max-width: 140px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 500;
  }
  .ant-pro-page-container .ant-page-header-heading-title {
    font-size: ${({ theme }) => theme.fontSizeHeading2}px;
    letter-spacing: -0.035em;
    line-height: 1.3;
    font-weight: 650;
  }
  .ant-pro-page-container .ant-page-header-content {
    padding-top: 4px;
    color: ${({ theme }) => theme.colorTextSecondary};
  }
  .ant-pro-page-container .ant-page-header-heading-extra {
    max-width: 100%;
    white-space: normal;
  }
  .ant-pro-page-container .ant-pro-card {
    box-shadow: 0 0 0 1px ${({ theme }) => theme.colorBorderSecondary};
    min-width: 0;
  }
  .ant-pro-page-container .ant-pro-card-title {
    font-weight: 600;
    letter-spacing: -0.015em;
  }
  .ant-pro-page-container .ant-pro-table-list-toolbar-container {
    flex-wrap: wrap;
    gap: ${({ theme }) => theme.marginSM}px;
  }
  .ant-pro-page-container .ant-pro-table-list-toolbar-right {
    min-width: 0;
    justify-content: flex-start;
  }
  .ant-pro-page-container .ant-pro-table-list-toolbar-right > * {
    flex-wrap: wrap;
    min-width: 0;
    max-width: 100%;
  }
  .ant-pro-page-container .ant-pro-table-list-toolbar-right > div > * {
    max-width: 100%;
  }
  .ant-pro-page-container .ant-pro-card .ant-pro-table .ant-pro-card {
    box-shadow: none;
  }
  .ant-pro-page-container .ant-pro-card .ant-pro-table .ant-pro-card-body {
    padding-inline: 0;
  }
  .ant-pro-page-container .ant-table-wrapper {
    min-width: 0;
    max-width: 100%;
  }
  .ant-pro-page-container .ant-typography-secondary,
  .ant-pro-page-container .ant-list-item-meta-description {
    color: ${({ theme }) => theme.colorTextSecondary};
  }
  .ant-pro-page-container .ant-table-thead > tr > th {
    font-weight: 600;
    color: ${({ theme }) => theme.colorTextSecondary};
  }
  .ant-pro-page-container .ant-table-tbody > tr > td {
    border-color: ${({ theme }) => theme.colorBorderSecondary};
  }
  .ant-pro-page-container .ant-empty-description {
    color: ${({ theme }) => theme.colorTextSecondary};
    white-space: normal;
  }
  .ant-pro-page-container .ant-tabs-tab {
    font-weight: 500;
  }
  .ant-pro-page-container a:not(.ant-btn):not(:hover):not([class]),
  .ant-pro-page-container .ant-btn-link:not(:hover) {
    color: var(--panel-accent);
  }
  .ant-pro-layout a:focus-visible,
  .ant-pro-layout button:focus-visible,
  .ant-pro-layout [role="link"]:focus-visible {
    outline: 2px solid ${({ theme }) => theme.colorPrimary};
    outline-offset: 3px;
  }
  @media (max-width: 1024px) {
    .ant-pro-global-header .profile-menu > div > span:has(.account-name) {
      display: none;
    }
    .ant-pro-global-header .ant-pro-global-header-header-actions-avatar {
      padding-inline: 0;
    }
  }
  @media (max-width: 840px) {
    .ant-pro-global-header .ant-pro-global-header-right-content {
      min-width: 0 !important;
    }
    .ant-pro-global-header .indicator-label {
      display: none;
    }
    .ant-pro-global-header .compact-indicator {
      display: grid;
      place-items: center;
      width: 32px;
      height: 32px;
      color: ${({ theme }) => theme.colorTextSecondary};
    }
    .ant-pro-global-header .ant-pro-global-header-header-actions-item > a {
      padding-inline: 0;
    }
    .ant-pro-global-header .ant-pro-global-header-logo-mobile {
      display: none;
    }
    .ant-pro-global-header .account-switcher {
      width: min(220px, calc(100vw - 220px));
    }
    .ant-pro-page-container .ant-pro-table-list-toolbar-right {
      flex-basis: 100%;
    }
    .ant-pro-page-container .ant-table-placeholder .ant-empty {
      position: sticky;
      left: 0;
      width: min(100%, calc(100vw - 96px));
    }
    .ant-pro-page-container .ant-pro-page-container-children-container,
    .ant-pro-page-container .ant-pro-page-container-warp-page-header {
      padding-inline: 16px;
    }
    .ant-pro-page-container .ant-pro-card-header,
    .ant-pro-page-container .ant-pro-card-body {
      padding-inline: 16px;
    }
    .ant-pro-page-container .ant-page-header-heading {
      flex-wrap: wrap;
    }
    .ant-pro-page-container .ant-page-header-heading-title {
      font-size: ${({ theme }) => theme.fontSizeHeading3}px;
    }
  }
  @media (max-width: 480px) {
    .ant-pro-global-header {
      margin-inline: 8px;
    }
    .ant-pro-global-header .ant-pro-global-header-collapsed-button {
      margin-right: 8px;
    }
    .ant-pro-global-header .account-switcher .ant-select-prefix {
      display: none;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .ant-pro-layout *, .ant-pro-layout *::before, .ant-pro-layout *::after {
      transition-duration: 0s !important;
      animation-duration: 0s !important;
    }
  }
`;

export default PanelStyles;
