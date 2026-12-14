import type { AgentContact } from "./api"

const capabilities: Record<string, string> = {
  code_write: "修改代码", code_review: "审查代码", diff_analysis: "分析改动",
  preview: "预览页面", test_run: "运行测试", platform_change: "平台维护",
  planned: "预留", "read-only": "只读", "non-blocking review": "非阻塞审查",
  "demo recovery": "恢复演示", "scripted fallback": "备用脚本", "real file changes": "实际修改文件",
}

const targets: Record<string, string> = {
  "demo-frontend": "演示前端", "demo-backend": "演示后端", external: "外部项目",
  "external-frontend": "外部前端", "external-backend": "外部后端", "agenthub-platform": "AgentHub 平台",
  "*": "由任务选择",
}

export function capabilityLabel(tag: string) {
  return Object.hasOwn(capabilities, tag) ? capabilities[tag] : tag
}

export function targetLabel(target: string) {
  return Object.hasOwn(targets, target) ? targets[target] : target
}

export function contactAlias(agent: AgentContact) {
  return agent.mentionAlias || (["orchestrator", "frontend", "backend", "qa"].includes(agent.role) ? agent.role : null)
}

// Only filter the picker. History, settings and execution keep the complete registry.
export function sidebarContacts(agents: AgentContact[], mode: "direct" | "group") {
  return agents.filter(agent =>
    (agent.contactType === "custom" || (agent.contactType === "agent" && agent.role === "orchestrator")) &&
    agent.status === "available" && !!contactAlias(agent) &&
    (mode === "group" || agent.role !== "orchestrator"),
  )
}

export function contactSubtitle(agent: AgentContact) {
  if (agent.contactType === "service") return "系统服务"
  if (agent.contactType === "placeholder") return "预留角色"
  const alias = contactAlias(agent)
  return alias ? "@" + alias : agent.role
}
