module.exports = {
  presets: ['module:@react-native/babel-preset'],
  // 阶段 4.4：zod v4 的 ESM 入口里有 `export * as ns` 语法，Metro 默认不转译 node_modules，
  // 直接把该语法交给 Hermes 会报 "Export namespace should be first transformed by ..."。
  // 配套在 metro.config.js 里把 zod 加入 transformIgnorePatterns 白名单（两处必须同时改）。
  plugins: ['@babel/plugin-transform-export-namespace-from'],
};
