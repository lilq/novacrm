/** APP 入口：登录 → RootStack（底部 Tab + 线索详情）。 */

import React, { useState } from "react";
import { Text } from "react-native";
import { NavigationContainer, createNavigationContainerRef } from "@react-navigation/native";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { SafeAreaProvider } from "react-native-safe-area-context";
import LoginScreen from "./src/screens/LoginScreen";
import WorkbenchScreen from "./src/screens/WorkbenchScreen";
import LeadDetailScreen from "./src/screens/LeadDetailScreen";
import VisitSignScreen from "./src/screens/VisitSignScreen";
import AiCaptureScreen from "./src/screens/AiCaptureScreen";
import { LeadsScreen, Customer360Screen, TasksScreen, InboxScreen } from "./src/screens/SimpleScreens";
import { CustomerDetailScreen } from "./src/screens/CustomerDetailScreen";
import PoolScreen from "./src/screens/PoolScreen";
import BoardScreen from "./src/screens/BoardScreen";
import SettingsScreen from "./src/screens/SettingsScreen";
import SecurityScreen from "./src/screens/SecurityScreen";
import AskScreen from "./src/screens/AskScreen";
import KnowledgeScreen from "./src/screens/KnowledgeScreen";
import ReviewScreen from "./src/screens/ReviewScreen";
import CopilotScreen from "./src/screens/CopilotScreen";
import ApprovalScreen from "./src/screens/ApprovalScreen";
import BidScreen from "./src/screens/BidScreen";
import LibraryScreen from "./src/screens/LibraryScreen";
import TrackScreen from "./src/screens/TrackScreen";
import AskDataScreen from "./src/screens/AskDataScreen";
import { OpportunityListScreen, OpportunityDetailScreen } from "./src/screens/OppsScreen";
import { ContractsScreen, ReceivablesScreen, InvoicesScreen } from "./src/screens/BusinessScreens";
import { TargetTreeScreen, TargetBoardScreen, AssessmentsScreen } from "./src/screens/PerformanceScreens";
import { ReportsScreen, MergeCustomersScreen, CollisionsScreen, LeadImportScreen } from "./src/screens/CollabScreens";
import { AiTeamScreen, AiGovernanceScreen, AiConfigScreen, AiQualityScreen } from "./src/screens/AiTeamScreens";
import { InsightGovernanceScreen } from "./src/screens/InsightGovernanceScreen";
import { MemoryScreen } from "./src/screens/MemoryScreen";
import {
  GroupHubScreen, GroupApprovalsScreen, GroupReportsScreen, GroupBrowseScreen, GroupTargetsScreen,
  GroupCollisionsScreen, GroupMembersScreen, ApprovalFlowsScreen, GroupAuditScreen, GroupAiGovScreen,
} from "./src/screens/GroupScreens";
import { OrgScreen, FieldsFlowScreen, AuditScreen } from "./src/screens/AdminScreens";
import { AllFeaturesScreen, RegisterScreen } from "./src/screens/AllFeaturesScreen";
import ProvenanceScreen from "./src/screens/ProvenanceScreen";
import { CollectionSourcesScreen, FetchLogScreen, ReviewQueueScreen } from "./src/screens/CollectionScreens";
import { CalendarScreen, AccountScreen, AiEndpointsScreen } from "./src/screens/ExtrasScreens";
import { session } from "./src/api/client";
import { colors, extraColors } from "./src/theme/tokens";

const Tab = createBottomTabNavigator();
const RootStack = createNativeStackNavigator();
const navRef = createNavigationContainerRef();

function tabIcon(label: string) {
  return ({ focused }: { focused: boolean }) => (
    <Text style={{ fontSize: 18, opacity: focused ? 1 : 0.45 }}>{label}</Text>
  );
}

function MainTabs() {
  return (
    <Tab.Navigator screenOptions={{ tabBarActiveTintColor: colors.primary, headerTitleStyle: { fontSize: 16 } }}>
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
  const [showRegister, setShowRegister] = useState(false); // P47 注册引导(登录态外)

  // token 过期且刷新失败 → 回登录页（TECH §7：access 15min 一次性刷新）
  React.useEffect(() => {
    session.setAuthLostHandler(() => {
      session.clear();
      setAuthed(false);
    });
    // 管理员 MFA 宽限期到期：任何接口返回 AUTH.MFA_ENROLLMENT_REQUIRED → 跳到账号安全页绑定
    session.setMfaRequiredHandler(() => {
      if (navRef.isReady()) navRef.navigate("Account" as never);
    });
  }, [authed]);

  return (
    <SafeAreaProvider>
      <NavigationContainer ref={navRef}>
        <RootStack.Navigator screenOptions={{ headerTitleStyle: { fontSize: 16 } }}>
          {authed ? (
            <>
              <RootStack.Screen name="MainTabs" component={MainTabs} options={{ headerShown: false }} />
              <RootStack.Screen name="LeadDetail" component={LeadDetailScreen} options={{ title: "线索详情" }} />
              <RootStack.Screen name="CustomerDetail" component={CustomerDetailScreen} options={{ title: "客户 360" }} />
              <RootStack.Screen name="AiCapture" component={AiCaptureScreen} options={{ title: "AI 录入" }} />
              <RootStack.Screen name="Board" component={BoardScreen} options={{ title: "商机看板" }} />
              <RootStack.Screen name="Settings" component={SettingsScreen} options={{ title: "设置" }} />
              <RootStack.Screen name="Security" component={SecurityScreen} options={{ title: "安全态势" }} />
              <RootStack.Screen name="Ask" component={AskScreen} options={{ title: "问一问" }} />
              <RootStack.Screen name="Knowledge" component={KnowledgeScreen} options={{ title: "知识库" }} />
              <RootStack.Screen name="KbReview" component={ReviewScreen} options={{ title: "待审区" }} />
              <RootStack.Screen name="Provenance" component={ProvenanceScreen} options={{ title: "出处与失效" }} />
              <RootStack.Screen name="Copilot" component={CopilotScreen} options={{ title: "AI 助手" }} />
              <RootStack.Screen name="Approval" component={ApprovalScreen} options={{ title: "审批中心" }} />
              <RootStack.Screen name="Bid" component={BidScreen} options={{ title: "投标中心" }} />
              <RootStack.Screen name="Library" component={LibraryScreen} options={{ title: "三库查看" }} />
              <RootStack.Screen name="Track" component={TrackScreen} options={{ title: "外勤轨迹" }} />
              <RootStack.Screen name="AskData" component={AskDataScreen} options={{ title: "AI 问数" }} />
              <RootStack.Screen name="OppList" component={OpportunityListScreen} options={{ title: "商机列表" }} />
              <RootStack.Screen name="OppDetail" component={OpportunityDetailScreen} options={{ title: "商机详情" }} />
              <RootStack.Screen name="AllFeatures" component={AllFeaturesScreen} options={{ title: "全部功能" }} />
              <RootStack.Screen name="Register" component={RegisterScreen} options={{ title: "创建工作区" }} />
              <RootStack.Screen name="Contracts" component={ContractsScreen} options={{ title: "合同" }} />
              <RootStack.Screen name="Receivables" component={ReceivablesScreen} options={{ title: "回款台账" }} />
              <RootStack.Screen name="Invoices" component={InvoicesScreen} options={{ title: "发票" }} />
              <RootStack.Screen name="MergeCustomers" component={MergeCustomersScreen} options={{ title: "客户合并" }} />
              <RootStack.Screen name="Collisions" component={CollisionsScreen} options={{ title: "撞单申请" }} />
              <RootStack.Screen name="LeadImport" component={LeadImportScreen} options={{ title: "线索导入" }} />
              <RootStack.Screen name="Reports" component={ReportsScreen} options={{ title: "报表中心" }} />
              <RootStack.Screen name="TargetTree" component={TargetTreeScreen} options={{ title: "目标树" }} />
              <RootStack.Screen name="TargetBoard" component={TargetBoardScreen} options={{ title: "达成看板" }} />
              <RootStack.Screen name="Assessments" component={AssessmentsScreen} options={{ title: "考核表" }} />
              <RootStack.Screen name="AiTeam" component={AiTeamScreen} options={{ title: "AI 团队" }} />
              <RootStack.Screen name="AiGovernance" component={AiGovernanceScreen} options={{ title: "AI 治理台" }} />
              <RootStack.Screen name="AiConfig" component={AiConfigScreen} options={{ title: "AI 配置" }} />
              <RootStack.Screen name="AiQuality" component={AiQualityScreen} options={{ title: "AI 质量承诺" }} />
              <RootStack.Screen name="InsightGovernance" component={InsightGovernanceScreen} options={{ title: "洞察治理" }} />
              <RootStack.Screen name="Memory" component={MemoryScreen} options={{ title: "我的记忆" }} />
              <RootStack.Screen name="Org" component={OrgScreen} options={{ title: "组织与角色" }} />
              <RootStack.Screen name="FieldsFlow" component={FieldsFlowScreen} options={{ title: "字段与流程" }} />
              <RootStack.Screen name="Audit" component={AuditScreen} options={{ title: "日志与回收站" }} />
              <RootStack.Screen name="GroupHub" component={GroupHubScreen} options={{ title: "集团工作台" }} />
              <RootStack.Screen name="GroupApprovals" component={GroupApprovalsScreen} options={{ title: "集团审批待办" }} />
              <RootStack.Screen name="GroupReports" component={GroupReportsScreen} options={{ title: "集团视图报表" }} />
              <RootStack.Screen name="GroupBrowse" component={GroupBrowseScreen} options={{ title: "子公司只读浏览" }} />
              <RootStack.Screen name="GroupTargets" component={GroupTargetsScreen} options={{ title: "集团目标" }} />
              <RootStack.Screen name="GroupCollisions" component={GroupCollisionsScreen} options={{ title: "撞单仲裁" }} />
              <RootStack.Screen name="GroupMembers" component={GroupMembersScreen} options={{ title: "集团成员与管辖" }} />
              <RootStack.Screen name="ApprovalFlows" component={ApprovalFlowsScreen} options={{ title: "审批组策略" }} />
              <RootStack.Screen name="GroupAudit" component={GroupAuditScreen} options={{ title: "跨租户审计" }} />
              <RootStack.Screen name="GroupAiGov" component={GroupAiGovScreen} options={{ title: "集团 AI 治理" }} />
              <RootStack.Screen name="CollectionSources" component={CollectionSourcesScreen} options={{ title: "采集源管理" }} />
              <RootStack.Screen name="FetchLogs" component={FetchLogScreen} options={{ title: "抓取日志" }} />
              <RootStack.Screen name="ReviewQueue" component={ReviewQueueScreen} options={{ title: "复核队列" }} />
              <RootStack.Screen name="Calendar" component={CalendarScreen} options={{ title: "日历" }} />
              <RootStack.Screen name="Account" component={AccountScreen} options={{ title: "账号与安全" }} />
              <RootStack.Screen name="AiEndpoints" component={AiEndpointsScreen} options={{ title: "AI 服务商" }} />
            </>
          ) : showRegister ? (
            <RootStack.Screen name="RegisterEntry" options={{ title: "创建工作区" }}>
              {() => <RegisterScreen onDone={() => setShowRegister(false)} />}
            </RootStack.Screen>
          ) : (
            <RootStack.Screen name="Login" options={{ headerShown: false }}>
              {() => (
                <LoginScreen
                  onLogin={(token, tenantId, _tenants, refreshToken) => {
                    session.set(token, tenantId, refreshToken);
                    setAuthed(true);
                  }}
                  onRegister={() => setShowRegister(true)}
                />
              )}
            </RootStack.Screen>
          )}
        </RootStack.Navigator>
      </NavigationContainer>
    </SafeAreaProvider>
  );
}
