module.exports = {
  preset: '@react-native/jest-preset',
  // 工作区包（@nova/shared 等）以 TS 源码被引用，需交给 babel 转译（默认忽略 node_modules）。
  transformIgnorePatterns: [
    'node_modules/(?!((jest-)?react-native|@react-native(-community)?|@nova|react-native-.*)/)',
  ],
};
