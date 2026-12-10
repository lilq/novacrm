const path = require('path');
const { getDefaultConfig, mergeConfig } = require('@react-native/metro-config');

/**
 * Metro configuration
 * https://reactnative.dev/docs/metro
 *
 * @type {import('@react-native/metro-config').MetroConfig}
 */
const sharedSchemas = path.resolve(__dirname, '../../packages/shared/src/schemas/index.ts');

const config = {
  // pnpm 布局下依赖符号链接指向仓库根 node_modules/.pnpm，须纳入监视范围
  watchFolders: [path.resolve(__dirname, '../..')],
  transformer: {
    // 默认只转译 RN 系；zod v4 的 ESM 需要 babel 处理（见 babel.config.js 的同批注释）
    transformIgnorePatterns: [
      'node_modules/(?!((jest-)?react-native|@react-native(-community)?|@react-navigation|react-native-.*|zod)/)',
    ],
  },
  resolver: {
    // 阶段 4.4：`@nova/shared/schemas` 是子路径导出（web 走 Vite alias）。
    // 不启用 unstable_enablePackageExports：那会连带改动所有依赖的解析语义；
    // 这里只为本仓自有包加一条显式映射，范围最小。
    resolveRequest: (context, moduleName, platform) => {
      if (moduleName === '@nova/shared/schemas') {
        return context.resolveRequest(context, sharedSchemas, platform);
      }
      return context.resolveRequest(context, moduleName, platform);
    },
  },
};

module.exports = mergeConfig(getDefaultConfig(__dirname), config);
