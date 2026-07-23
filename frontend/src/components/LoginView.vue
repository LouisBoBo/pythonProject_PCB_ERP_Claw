<template>
  <div class="login-page">
    <form class="login-card" @submit.prevent="onSubmit">
      <img class="brand-logo" src="/logo.png" alt="江西中软" />
      <h1>江西中软</h1>
      <p class="subtitle">PCB 元器件采购智能助手</p>

      <label>
        用户名
        <input v-model="username" autocomplete="username" required />
      </label>
      <label>
        密码
        <input v-model="password" type="password" autocomplete="current-password" required />
      </label>

      <p v-if="error" class="error">{{ error }}</p>

      <button type="submit" :disabled="loading">
        {{ loading ? '登录中...' : '登录' }}
      </button>
      <p class="hint">默认账号 Louis / Louis123（可在 .env 的 AUTH_USERS 修改）</p>
    </form>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { login } from '../api/auth.js'

const emit = defineEmits(['success'])

const username = ref('Louis')
const password = ref('Louis123')
const loading = ref(false)
const error = ref('')

async function onSubmit() {
  loading.value = true
  error.value = ''
  try {
    const data = await login(username.value.trim(), password.value)
    emit('success', data.user)
  } catch (e) {
    error.value = e.message || '登录失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(160deg, #0f172a 0%, #1e293b 45%, #0ea5e9 160%);
  padding: 24px;
}
.login-card {
  width: 100%;
  max-width: 400px;
  background: #fff;
  border-radius: 16px;
  padding: 36px 28px 28px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.25);
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.brand-logo {
  width: 64px;
  height: 64px;
  margin: 0 auto 4px;
  border-radius: 12px;
}
h1 {
  text-align: center;
  font-size: 24px;
  margin: 0;
  color: #0f172a;
}
.subtitle {
  text-align: center;
  color: #64748b;
  margin: -6px 0 8px;
  font-size: 14px;
}
label {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: #334155;
  font-weight: 600;
}
input {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 14px;
}
button {
  margin-top: 8px;
  border: none;
  border-radius: 10px;
  padding: 12px;
  background: linear-gradient(135deg, #0ea5e9 0%, #6366f1 100%);
  color: #fff;
  font-weight: 600;
  cursor: pointer;
}
button:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}
.error {
  color: #dc2626;
  font-size: 13px;
  margin: 0;
}
.hint {
  text-align: center;
  color: #94a3b8;
  font-size: 12px;
  margin: 4px 0 0;
}
</style>
