module.exports = {
  preset: '@react-native/jest-preset',
  // 工作区包（@nova/shared 等）以 TS 源码被引用，需交给 babel 转译（默认忽略 node_modules）。
  transformIgnorePatterns: [
    'node_modules/(?!((jest-)?react-native|@react-native(-community)?|@nova|react-native-.*)/)',
  ],
  moduleNameMapper: {
    // 阶段 4.4：`@nova/shared/schemas` 是子路径导出——Metro 侧由 metro.config.js 的
    // resolveRequest 映射，Jest 侧需要等价映射，否则共享 schema 的单测解析不到。
    '^@nova/shared/schemas$': '<rootDir>/../../packages/shared/src/schemas/index.ts',
  },
};
