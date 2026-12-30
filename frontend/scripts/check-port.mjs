/** 启动前检查 DecisionFlow 前端端口是否被占用，避免自动切换端口导致前后端配置失配。 */
import net from 'node:net'

const port = Number(process.env.VITE_DEV_PORT || 5174)
const host = '127.0.0.1'
const socket = net.createConnection({ host, port })

socket.on('connect', () => {
  socket.destroy()
  console.error(
    `\n[DecisionFlow] 端口 ${host}:${port} 已被占用，已停止启动以防自动切换端口。\n` +
    `  - 若这是 Hillstrom 或其他项目的服务，请保留其进程；DecisionFlow 默认使用 5174。\n` +
    `  - 若需更换端口，请设置环境变量 VITE_DEV_PORT，并同步后端 DECISIONFLOW_CORS_ORIGINS 与 VITE_API_BASE。\n` +
    `  - 查看占用进程：netstat -ano | findstr :${port}\n`
  )
  process.exit(1)
})

socket.on('error', (err) => {
  if (err.code === 'ECONNREFUSED') {
    console.log(`[DecisionFlow] 端口 ${host}:${port} 可用`)
    process.exit(0)
  }
  console.error(`[DecisionFlow] 端口检查失败：${err.message}`)
  process.exit(1)
})
