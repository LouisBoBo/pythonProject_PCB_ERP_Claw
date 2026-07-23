<template>
  <LoginView v-if="!authed" @success="onLoginSuccess" />
  <div v-else class="app-container">
    <!-- 侧边栏 -->
    <Sidebar
      :sessions="sessions"
      :current-thread-id="currentThreadId"
      :current-user="currentUser"
      @select-session="handleSelectSession"
      @new-chat="handleNewChat"
      @delete-session="handleDeleteSession"
      @logout="handleLogout"
    />

    <!-- 主内容区 -->
    <main class="main-content">
      <!-- 对话区域 -->
      <ChatArea
        :messages="messages"
        :streaming="isStreaming || isResuming"
        :show-tool-calls="showToolCalls"
      />

      <!-- ★ 人工介入中断横幅（数据补充 / HITL 审批） -->
      <InterruptBanner
        v-if="interruptData"
        :interrupt-data="interruptData"
        :submitting="isResuming"
        @resume="handleResume"
      />

      <!-- 输入区域：中断激活时隐藏，正常/流式时显示 -->
      <InputArea
        v-if="!interruptData"
        @send="handleSend"
        @stop="handleStop"
        @toggle-tool-calls="showToolCalls = $event"
        :disabled="false"
        :streaming="isStreaming"
        :show-tool-calls="showToolCalls"
      />
    </main>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import Sidebar from './components/Sidebar.vue'
import ChatArea from './components/ChatArea.vue'
import InputArea from './components/InputArea.vue'
import InterruptBanner from './components/InterruptBanner.vue'
import LoginView from './components/LoginView.vue'
import { streamChat, resumeChat } from './api/chat.js'
import { getSessions, getMessages, deleteSession } from './api/history.js'
import { fetchMe, logout, isLoggedIn, getStoredUser } from './api/auth.js'
import { normalizeMarkdown } from './utils/markdownTables.js'
import { attachOrphanChartsToMessages } from './utils/chartEmbed.js'

/**
 * DeepAgent 聊天应用主组件
 *
 * 消息流按时间顺序混合展示：
 *   [user] → [assistant 文本] → [tool 调用] → [assistant 文本] → ...
 * 支持 Human-in-the-Loop 中断：
 *   ... → [interrupt] → [用户决策/补充] → [继续]
 */

// ============================================================
// 状态定义
// ============================================================

// 会话列表
const sessions = ref([])
// 当前会话 ID
const currentThreadId = ref(null)
// 消息列表（混合 user/assistant/tool，按时间顺序）
const messages = ref([])
// 是否正在流式输出
const isStreaming = ref(false)
// 是否正在处理中断恢复
const isResuming = ref(false)
// 是否显示工具调用
const showToolCalls = ref(true)
// 中断数据（null = 无中断，object = 有中断等待处理）
const interruptData = ref(null)
// 登录态
const authed = ref(isLoggedIn())
const currentUser = ref(getStoredUser())
// AbortController 用于停止流式请求
let abortController = null

/** 内部管家工具：对用户无信息量，界面不展示 */
const HIDDEN_TOOL_NAMES = new Set([
  'write_todos',
  'read_todos',
  'todo_write',
  'todo_read',
  'compact_conversation',
  // 成稿工具：正文已流式进助手气泡，再展示卡片会像「报告完了还在干活」
  'emit_procurement_report',
])

function isHiddenToolName(name) {
  const n = String(name || '').toLowerCase()
  return (
    HIDDEN_TOOL_NAMES.has(n) ||
    n.includes('todo') ||
    n.includes('emit_procurement_report')
  )
}

/** 标记工具完成；task 卡片创建得很早，完成后挪到列表末尾，避免「先完成再分析」错觉 */
function finishToolMessage(tool) {
  if (!tool || isHiddenToolName(tool.name)) return
  const idx = messages.value.findIndex(
    (m) => m.role === 'tool' && m.id === tool.id
  )
  if (idx < 0) return
  const toolMsg = messages.value[idx]
  if (tool.text !== undefined || tool.images !== undefined) {
    toolMsg.text = tool.text || toolMsg.text || ''
    toolMsg.images = tool.images || toolMsg.images || []
  }
  toolMsg.tool_status = 'done'
  const name = String(tool.name || toolMsg.tool_name || '').toLowerCase()
  const isTask = name === 'task' || name.endsWith('/task') || name.endsWith(':task')
  if (isTask && idx < messages.value.length - 1) {
    messages.value.splice(idx, 1)
    messages.value.push(toolMsg)
  }
}

/** 发送后立即插入「思考中」占位，避免长时间空白 */
function pushThinkingPlaceholder() {
  messages.value.push({
    id: `thinking-${Date.now()}`,
    role: 'assistant',
    content: '',
    thinking: true,
    source: 'main'
  })
}

/** 工具开始前移除空的思考占位，避免残留空白气泡 */
function removeEmptyThinkingBubble() {
  const last = messages.value[messages.value.length - 1]
  if (last && last.role === 'assistant' && !last.content && (last.thinking || last.id?.startsWith('thinking-'))) {
    messages.value.pop()
  }
}

/** 流结束后重整仪表盘/报告 Markdown（与后端 normalize 对齐） */
function normalizeAssistantMessagesInPlace() {
  for (const m of messages.value) {
    if (m.role !== 'assistant' || !m.content) continue
    if (
      /采购仪表盘|月度采购趋势|本月采购额|\*\*供应结构\*\*/.test(m.content) ||
      (/\|\s*(?:列\s*[12]|项目)\s*\|/.test(m.content) &&
        /(?:\d{1,2}\s*月|20\d{2}-\d{2})/.test(m.content))
    ) {
      m.content = normalizeMarkdown(m.content)
    }
  }
  // 通用：本轮工具图未写入正文时自动补嵌（不依赖具体业务问句）
  attachOrphanChartsToMessages(messages.value)
}

/** 用服务端终审正文覆盖流式脏稿（suggested_markdown 强制注入后） */
function applyFinalAssistants(finalAssistants) {
  if (!Array.isArray(finalAssistants) || !finalAssistants.length) return
  let idx = messages.value.length - 1
  for (let i = finalAssistants.length - 1; i >= 0; i--) {
    while (idx >= 0 && messages.value[idx].role !== 'assistant') idx -= 1
    if (idx < 0) break
    const next = finalAssistants[i]
    if (typeof next === 'string' && next.trim()) {
      messages.value[idx].content = next
    }
    idx -= 1
  }
}

// ============================================================
// 生命周期
// ============================================================

function onAuthRequired() {
  authed.value = false
  currentUser.value = null
}

async function onLoginSuccess(user) {
  currentUser.value = user
  authed.value = true
  await loadSessions()
}

function handleLogout() {
  logout()
  authed.value = false
  currentUser.value = null
  sessions.value = []
  messages.value = []
  currentThreadId.value = null
}

/**
 * 组件挂载时校验登录并加载会话列表
 */
onMounted(async () => {
  window.addEventListener('auth:required', onAuthRequired)
  if (!authed.value) return
  try {
    currentUser.value = await fetchMe()
    await loadSessions()
  } catch (e) {
    authed.value = false
    currentUser.value = null
  }
})

onUnmounted(() => {
  window.removeEventListener('auth:required', onAuthRequired)
})

// ============================================================
// 会话管理
// ============================================================

/**
 * 加载会话列表
 */
async function loadSessions() {
  try {
    const response = await getSessions(1, 100)
    sessions.value = response.sessions || []
  } catch (error) {
    console.error('[App] 加载会话列表失败:', error)
    sessions.value = []
  }
}

/**
 * 选择会话
 */
async function handleSelectSession(threadId) {
  if (threadId === currentThreadId.value) return

  currentThreadId.value = threadId
  interruptData.value = null  // 切换会话时清除中断状态
  await loadMessages(threadId)
}

/**
 * 新建对话
 */
function handleNewChat() {
  // 如果有正在进行的请求，取消它
  if (abortController) {
    abortController.abort()
    abortController = null
  }
  isStreaming.value = false
  isResuming.value = false
  interruptData.value = null
  currentThreadId.value = null
  messages.value = []
}

/**
 * 删除会话
 */
async function handleDeleteSession(threadId) {
  try {
    await deleteSession(threadId)
    await loadSessions()

    if (currentThreadId.value === threadId) {
      handleNewChat()
    }
  } catch (error) {
    console.error('[App] 删除会话失败:', error)
    alert('删除会话失败，请重试')
  }
}

/**
 * 加载会话消息
 */
async function loadMessages(threadId) {
  try {
    const response = await getMessages(threadId)
    const raw = response.messages || []
    messages.value = raw.filter((m) => {
      if (m.role === 'tool' && isHiddenToolName(m.tool_name)) return false
      if (m.role === 'system') return false
      const text = String(m.content || '')
      return !text.includes('【系统上下文') && !text.includes('勿向用户复述')
    })
  } catch (error) {
    console.error('[App] 加载会话消息失败:', error)
    messages.value = []
  }
}

// ============================================================
// 停止对话
// ============================================================

/**
 * 停止当前对话
 */
function handleStop() {
  if (abortController) {
    abortController.abort()
    abortController = null
    isStreaming.value = false
    isResuming.value = false
    console.log('[App] 用户停止了对话')
  }
}

// ============================================================
// 消息发送
// ============================================================

/**
 * 发送消息
 */
async function handleSend(message) {
  if (isStreaming.value) return

  // 添加用户消息
  messages.value.push({
    id: `user-${Date.now()}`,
    role: 'user',
    content: message
  })

  // 清除中断状态（如果有）
  interruptData.value = null

  // 设置流式状态，并立刻展示思考中（避免数十秒空白）
  isStreaming.value = true
  pushThinkingPlaceholder()

  // 创建新的 AbortController
  abortController = new AbortController()

  try {
    const result = await streamChat(
      message,
      currentThreadId.value,
      {
        // 接收到 token 时的回调
        // 接收到 token 时的回调：报告流式写入 assistant 气泡
        // 若上一条是 tool，则新开气泡（完整报告独立展示）；连续 token 追加到同一条
        onToken: (content, source) => {
          if (
            typeof content === 'string' &&
            (content.includes('【系统上下文') || content.includes('勿向用户复述'))
          ) {
            return
          }
          const lastMsg = messages.value[messages.value.length - 1]
          if (lastMsg && lastMsg.role === 'assistant') {
            if (lastMsg.thinking) lastMsg.thinking = false
            lastMsg.content += content
            if (source) lastMsg.source = source
            if (
              String(lastMsg.content || '').includes('【系统上下文') ||
              String(lastMsg.content || '').includes('勿向用户复述')
            ) {
              messages.value.pop()
            }
          } else {
            messages.value.push({
              id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
              role: 'assistant',
              content: content,
              source: source || 'main'
            })
          }
        },

        // 工具开始调用时的回调
        onToolStart: (tool) => {
          if (isHiddenToolName(tool.name)) return
          removeEmptyThinkingBubble()
          const isEmit = String(tool.name || '').includes('emit_procurement_report')
          messages.value.push({
            id: tool.id,
            role: 'tool',
            tool_name: tool.name,
            args: '',
            text: isEmit ? '正在生成完整报告…' : '',
            images: [],
            source: tool.source || 'main',
            tool_status: 'calling',
            hide_args: isEmit
          })
        },

        // 工具参数片段的回调（emit 正文由后端投影为 token，勿把 JSON args 拼进气泡）
        onToolArgs: (args, source) => {
          for (let i = messages.value.length - 1; i >= 0; i--) {
            const m = messages.value[i]
            if (m.role === 'tool' && m.tool_status === 'calling') {
              const name = String(m.tool_name || '').toLowerCase()
              if (name.includes('emit_procurement_report') || m.hide_args) {
                break
              }
              m.args += args
              break
            }
          }
        },

        // 工具结果返回时的回调
        onToolResult: (tool) => {
          finishToolMessage(tool)
        },

        // 工具调用结束时的回调
        onToolEnd: (tool) => {
          if (tool) {
            let toolMsg = null
            for (let i = messages.value.length - 1; i >= 0; i--) {
              if (messages.value[i].role === 'tool' && messages.value[i].id === tool.id) {
                toolMsg = messages.value[i]
                break
              }
            }
            if (toolMsg && toolMsg.tool_status === 'calling') {
              toolMsg.tool_status = 'done'
            }
          }
          // 兜底：将所有仍在 calling 的工具标记为 done
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
        },

        // ★ 中断检测回调
        onInterrupt: (data) => {
          console.log('[App] 检测到中断:', data.interrupt_type)
          // 兜底：将所有 calling 状态的工具标记为 done
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
          // 清理空的 assistant 消息
          messages.value = messages.value.filter(m => {
            if (m.role === 'assistant' && !m.content) return false
            return true
          })
          // 设置中断数据，触发 InterruptBanner 显示
          interruptData.value = data
        },

        // 流结束时的回调
        onDone: async (data) => {
          // 确保所有工具调用都标记为完成
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
          // 服务端终审正文（含强制 suggested_markdown / 报告组装）覆盖流式脏稿
          applyFinalAssistants(data.final_assistants)
          normalizeAssistantMessagesInPlace()
          messages.value = messages.value.filter(m => {
            if (m.role === 'assistant' && !m.content && !data.aborted) {
              return false
            }
            return true
          })
          if (data.aborted) {
            const lastMsg = messages.value[messages.value.length - 1]
            if (lastMsg && lastMsg.role === 'assistant' && !lastMsg.content) {
              lastMsg.content = '（对话已停止）'
            }
          }
          if (data.thread_id && !currentThreadId.value && !data.interrupted) {
            currentThreadId.value = data.thread_id
            loadSessions()
          }
          // 企业级：以服务端落库的组装结果为准，避免流式碎片残留
          if (data.thread_id && !data.interrupted && !data.aborted) {
            try {
              await loadMessages(data.thread_id)
            } catch (e) {
              console.warn('[App] 流结束后重载消息失败，保留本地终审结果', e)
            }
          }
        },

        // 发生错误时的回调
        onError: (error) => {
          console.error('[App] 对话错误:', error)
          const lastMsg = messages.value[messages.value.length - 1]
          if (lastMsg && lastMsg.role === 'assistant' && !lastMsg.content) {
            lastMsg.content = `抱歉，发生了错误：${error.message}`
          } else {
            messages.value.push({
              id: `assistant-${Date.now()}`,
              role: 'assistant',
              content: `抱歉，发生了错误：${error.message}`,
              source: 'main'
            })
          }
        }
      },
      abortController.signal
    )
  } catch (error) {
    if (error.name === 'AbortError') {
      console.log('[App] 请求已被取消')
    } else {
      console.error('[App] 发送消息失败:', error)
      // 兜底：若流式回调未写入错误文案，这里补一条
      const lastMsg = messages.value[messages.value.length - 1]
      const tip = `抱歉，发生了错误：${error.message || error}`
      if (!lastMsg || lastMsg.role !== 'assistant' || !String(lastMsg.content || '').includes('发生了错误')) {
        if (lastMsg && lastMsg.role === 'assistant' && !lastMsg.content) {
          lastMsg.content = tip
        } else {
          messages.value.push({
            id: `assistant-${Date.now()}`,
            role: 'assistant',
            content: tip,
            source: 'main'
          })
        }
      }
    }
  } finally {
    removeEmptyThinkingBubble()
    isStreaming.value = false
    abortController = null
  }
}
/**
 * 处理中断恢复（由 InterruptBanner 触发）
 *
 * @param {Object} resumeData - 恢复数据：
 *   - 数据补充: { supplement: "..." }
 *   - HITL 审批: { decisions: [{ type: "approve" }] }
 */
async function handleResume(resumeData) {
  if (isResuming.value || !currentThreadId.value) return

  isResuming.value = true
  isStreaming.value = true
  pushThinkingPlaceholder()

  // 创建新的 AbortController
  abortController = new AbortController()

  try {
    const result = await resumeChat(
      currentThreadId.value,
      resumeData,
      {
        onToken: (content, source) => {
          if (
            typeof content === 'string' &&
            (content.includes('【系统上下文') || content.includes('勿向用户复述'))
          ) {
            return
          }
          const lastMsg = messages.value[messages.value.length - 1]
          if (lastMsg && lastMsg.role === 'assistant') {
            if (lastMsg.thinking) lastMsg.thinking = false
            lastMsg.content += content
            if (source) lastMsg.source = source
            if (
              String(lastMsg.content || '').includes('【系统上下文') ||
              String(lastMsg.content || '').includes('勿向用户复述')
            ) {
              messages.value.pop()
            }
          } else {
            messages.value.push({
              id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
              role: 'assistant',
              content: content,
              source: source || 'main'
            })
          }
        },

        onToolStart: (tool) => {
          if (isHiddenToolName(tool.name)) return
          removeEmptyThinkingBubble()
          messages.value.push({
            id: tool.id,
            role: 'tool',
            tool_name: tool.name,
            args: '',
            text: '',
            images: [],
            source: tool.source || 'main',
            tool_status: 'calling'
          })
        },

        onToolArgs: (args, source) => {
          for (let i = messages.value.length - 1; i >= 0; i--) {
            if (messages.value[i].role === 'tool' && messages.value[i].tool_status === 'calling') {
              messages.value[i].args += args
              break
            }
          }
        },

        onToolResult: (tool) => {
          finishToolMessage(tool)
        },

        onToolEnd: (tool) => {
          if (tool) {
            for (let i = messages.value.length - 1; i >= 0; i--) {
              if (messages.value[i].role === 'tool' && messages.value[i].id === tool.id && messages.value[i].tool_status === 'calling') {
                messages.value[i].tool_status = 'done'
                break
              }
            }
          }
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
        },

        // ★ 恢复后仍可能再次中断（如：先数据补充 → 再 HITL 审批）
        onInterrupt: (data) => {
          console.log('[App] 恢复后再次中断:', data.interrupt_type)
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
          messages.value = messages.value.filter(m => {
            if (m.role === 'assistant' && !m.content) return false
            return true
          })
          interruptData.value = data
        },

        onDone: async (data) => {
          for (const m of messages.value) {
            if (m.role === 'tool' && m.tool_status === 'calling') {
              m.tool_status = 'done'
            }
          }
          applyFinalAssistants(data.final_assistants)
          normalizeAssistantMessagesInPlace()
          messages.value = messages.value.filter(m => {
            if (m.role === 'assistant' && !m.content) return false
            return true
          })
          if (!data.interrupted) {
            interruptData.value = null
            if (data.thread_id && !currentThreadId.value) {
              currentThreadId.value = data.thread_id
              loadSessions()
            }
            if (data.thread_id && !data.aborted) {
              try {
                await loadMessages(data.thread_id)
              } catch (e) {
                console.warn('[App] 恢复流结束后重载消息失败', e)
              }
            }
          }
        },

        onError: (error) => {
          console.error('[App] 恢复对话错误:', error)
          interruptData.value = null  // 出错时清除中断状态，恢复普通输入
          const lastMsg = messages.value[messages.value.length - 1]
          if (lastMsg && lastMsg.role === 'assistant' && !lastMsg.content) {
            lastMsg.content = `抱歉，发生了错误：${error.message}`
          } else {
            messages.value.push({
              id: `assistant-${Date.now()}`,
              role: 'assistant',
              content: `抱歉，发生了错误：${error.message}`,
              source: 'main'
            })
          }
        }
      },
      abortController.signal
    )
  } catch (error) {
    if (error.name === 'AbortError') {
      console.log('[App] 恢复请求已被取消')
    } else {
      console.error('[App] 恢复请求失败:', error)
    }
  } finally {
    removeEmptyThinkingBubble()
    isResuming.value = false
    isStreaming.value = false
    abortController = null
  }
}
</script>

<style scoped>
.app-container {
  display: flex;
  height: 100vh;
  background: #f8fafc;
  position: relative;
  overflow: hidden;
}

.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  width: 100%;
  background: #ffffff;
  position: relative;
  border-left: 1px solid #e2e8f0;
  box-shadow: 0 0 20px rgba(0, 0, 0, 0.05);
}
</style>
