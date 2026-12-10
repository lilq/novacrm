/** 共享 WS 内核（阶段 4.2）：帧协议与连接会话分文件，统一由本入口导出。
 *  传输层（WebSocket/存储）由调用方注入——web 用浏览器 WebSocket + localStorage，
 *  mobile 用 RN WebSocket + AsyncStorage，避免把平台 API 拖进共享包。 */
export * from "./frames";
export * from "./session";
