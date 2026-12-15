import { fileURLToPath } from 'node:url'

export const name = 'dsh-douyin-studio'
export const inject = ['mcpManager']

// The manager scopes the server and all discovered tools to this plugin's lifetime.
export function apply(ctx) {
  const python = process.env.DY_STUDIO_PYTHON?.trim() ||
    (process.platform === 'win32' ? 'python' : 'python3')
  ctx.mcpManager.register('douyin_studio', {
    transport: 'stdio',
    command: python,
    args: ['-B', '-X', 'utf8', '-u', fileURLToPath(new URL('../server.py', import.meta.url))],
    cwd: fileURLToPath(new URL('../', import.meta.url)),
    toolCallTimeoutMs: 300_000
  })
}
