/** APP 入口（I0 骨架）：登录 → 底部 Tab（工作台/线索/客户/任务/Inbox），与 PC 同源接口。 */

import React, { useState } from "react";
import { Text } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { SafeAreaProvider } from "react-native-safe-area-context";
import LoginScreen from "./src/screens/LoginScreen";
import WorkbenchScreen from "./src/screens/WorkbenchScreen";
import { LeadsScreen, Customer360Screen, TasksScreen, InboxScreen } from "./src/screens/SimpleScreens";
import { session } from "./src/api/client";

const Tab = createBottomTabNavigator();

function tabIcon(label: string) {
  return ({ focused }: { focused: boolean }) => (
    <Text style={{ fontSize: 18, opacity: focused ? 1 : 0.45 }}>{label}</Text>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(false);

  return (
    <SafeAreaProvider>
      <NavigationContainer>
        {authed ? (
          <Tab.Navigator screenOptions={{ tabBarActiveTintColor: "#2563eb", headerTitleStyle: { fontSize: 16 } }}>
            <Tab.Screen name="Workbench" options={{ title: "工作台", tabBarIcon: tabIcon("🏠") }} component={WorkbenchScreen} />
            <Tab.Screen name="Leads" options={{ title: "线索", tabBarIcon: tabIcon("📋") }} component={LeadsScreen} />
            <Tab.Screen name="Customers" options={{ title: "客户", tabBarIcon: tabIcon("🏢") }} component={Customer360Screen} />
            <Tab.Screen name="Tasks" options={{ title: "任务", tabBarIcon: tabIcon("✅") }} component={TasksScreen} />
            <Tab.Screen name="Inbox" options={{ title: "Inbox", tabBarIcon: tabIcon("📥") }} component={InboxScreen} />
          </Tab.Navigator>
        ) : (
          <LoginScreen
            onLogin={(token, tenantId) => {
              session.set(token, tenantId);
              setAuthed(true);
            }}
          />
        )}
      </NavigationContainer>
    </SafeAreaProvider>
  );
}
