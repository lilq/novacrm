/** APP 入口：登录 → RootStack（底部 Tab + 线索详情）。 */

import React, { useState } from "react";
import { Text } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { SafeAreaProvider } from "react-native-safe-area-context";
import LoginScreen from "./src/screens/LoginScreen";
import WorkbenchScreen from "./src/screens/WorkbenchScreen";
import LeadDetailScreen from "./src/screens/LeadDetailScreen";
import VisitSignScreen from "./src/screens/VisitSignScreen";
import AiCaptureScreen from "./src/screens/AiCaptureScreen";
import { LeadsScreen, Customer360Screen, TasksScreen, InboxScreen } from "./src/screens/SimpleScreens";
import PoolScreen from "./src/screens/PoolScreen";
import BoardScreen from "./src/screens/BoardScreen";
import SettingsScreen from "./src/screens/SettingsScreen";
import AskScreen from "./src/screens/AskScreen";
import KnowledgeScreen from "./src/screens/KnowledgeScreen";
import ReviewScreen from "./src/screens/ReviewScreen";
import CopilotScreen from "./src/screens/CopilotScreen";
import ApprovalScreen from "./src/screens/ApprovalScreen";
import BidScreen from "./src/screens/BidScreen";
import LibraryScreen from "./src/screens/LibraryScreen";
import TrackScreen from "./src/screens/TrackScreen";
import { session } from "./src/api/client";

const Tab = createBottomTabNavigator();
const RootStack = createNativeStackNavigator();

function tabIcon(label: string) {
  return ({ focused }: { focused: boolean }) => (
    <Text style={{ fontSize: 18, opacity: focused ? 1 : 0.45 }}>{label}</Text>
  );
}

function MainTabs() {
  return (
    <Tab.Navigator screenOptions={{ tabBarActiveTintColor: "#2563eb", headerTitleStyle: { fontSize: 16 } }}>
      <Tab.Screen name="Workbench" options={{ title: "工作台", tabBarIcon: tabIcon("🏠") }} component={WorkbenchScreen} />
      <Tab.Screen name="Leads" options={{ title: "线索", tabBarIcon: tabIcon("📋") }} component={LeadsScreen} />
      <Tab.Screen name="Customers" options={{ title: "客户", tabBarIcon: tabIcon("🏢") }} component={Customer360Screen} />
      <Tab.Screen name="Pool" options={{ title: "公海", tabBarIcon: tabIcon("🌊") }} component={PoolScreen} />
      <Tab.Screen name="Tasks" options={{ title: "任务", tabBarIcon: tabIcon("✅") }} component={TasksScreen} />
      <Tab.Screen name="Visits" options={{ title: "签到", tabBarIcon: tabIcon("📍") }} component={VisitSignScreen} />
      <Tab.Screen name="Inbox" options={{ title: "Inbox", tabBarIcon: tabIcon("📥") }} component={InboxScreen} />
    </Tab.Navigator>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(false);

  // token 过期且刷新失败 → 回登录页（TECH §7：access 15min 一次性刷新）
  React.useEffect(() => {
    session.setAuthLostHandler(() => {
      session.clear();
      setAuthed(false);
    });
  }, [authed]);

  return (
    <SafeAreaProvider>
      <NavigationContainer>
        <RootStack.Navigator screenOptions={{ headerTitleStyle: { fontSize: 16 } }}>
          {authed ? (
            <>
              <RootStack.Screen name="MainTabs" component={MainTabs} options={{ headerShown: false }} />
              <RootStack.Screen name="LeadDetail" component={LeadDetailScreen} options={{ title: "线索详情" }} />
              <RootStack.Screen name="AiCapture" component={AiCaptureScreen} options={{ title: "AI 录入" }} />
              <RootStack.Screen name="Board" component={BoardScreen} options={{ title: "商机看板" }} />
              <RootStack.Screen name="Settings" component={SettingsScreen} options={{ title: "设置" }} />
              <RootStack.Screen name="Ask" component={AskScreen} options={{ title: "问一问" }} />
              <RootStack.Screen name="Knowledge" component={KnowledgeScreen} options={{ title: "知识库" }} />
              <RootStack.Screen name="KbReview" component={ReviewScreen} options={{ title: "待审区" }} />
              <RootStack.Screen name="Copilot" component={CopilotScreen} options={{ title: "AI 助手" }} />
              <RootStack.Screen name="Approval" component={ApprovalScreen} options={{ title: "审批中心" }} />
              <RootStack.Screen name="Bid" component={BidScreen} options={{ title: "投标中心" }} />
              <RootStack.Screen name="Library" component={LibraryScreen} options={{ title: "三库查看" }} />
              <RootStack.Screen name="Track" component={TrackScreen} options={{ title: "外勤轨迹" }} />
            </>
          ) : (
            <RootStack.Screen name="Login" options={{ headerShown: false }}>
              {() => (
                <LoginScreen
                  onLogin={(token, tenantId, _tenants, refreshToken) => {
                    session.set(token, tenantId, refreshToken);
                    setAuthed(true);
                  }}
                />
              )}
            </RootStack.Screen>
          )}
        </RootStack.Navigator>
      </NavigationContainer>
    </SafeAreaProvider>
  );
}
