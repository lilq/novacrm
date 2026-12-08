const path = require('path');
const { getDefaultConfig, mergeConfig } = require('@react-native/metro-config');

/**
 * Metro configuration
 * https://reactnative.dev/docs/metro
 *
 * @type {import('@react-native/metro-config').MetroConfig}
 */
const repoRoot = path.resolve(__dirname, '../..');
const config = {
  // pnpm 布局下依赖符号链接指向仓库根 node_modules/.pnpm，须纳入监视范围
  watchFolders: [repoRoot],
  resolver: {
    // 双端共享层（TECH §9）：源码直连，Metro 需要显式映射（不走 pnpm 链接）
    extraNodeModules: {
      '@nova/api-client': path.resolve(repoRoot, 'packages/api-client/src'),
      '@nova/shared': path.resolve(repoRoot, 'packages/shared/src'),
    },
  },
};

module.exports = mergeConfig(getDefaultConfig(__dirname), config);
