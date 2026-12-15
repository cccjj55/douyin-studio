import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { apply, inject, name } from './index.js'

const root = fileURLToPath(new URL('../', import.meta.url))
const exposed = [
  'studio_status', 'studio_catalog', 'studio_demo', 'studio_read',
  'studio_reply', 'studio_edit', 'studio_review'
]

function registration() {
  const calls = []
  apply({ mcpManager: { register: (...args) => calls.push(args) } })
  assert.equal(calls.length, 1)
  assert.equal(calls[0][0], 'douyin_studio')
  return calls[0][1]
}

test('Cordis bundle loads one local MCP server without copying host credentials', () => {
  const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'))
  assert.equal(name, pkg.name)
  assert.deepEqual(inject, ['mcpManager'])
  const patch = readFileSync(join(root, pkg.dsh.bundle.patch), 'utf8')
  assert.ok(patch.includes('name: ' + name))
  const original = process.env.DY_STUDIO_PYTHON
  try {
    process.env.DY_STUDIO_PYTHON = 'C:/Python 3/python.exe'
    const spec = registration()
    assert.equal(spec.command, process.env.DY_STUDIO_PYTHON)
    assert.equal(spec.transport, 'stdio')
    assert.equal(resolve(spec.cwd), resolve(root))
    assert.equal(spec.args.at(-1), join(root, 'server.py'))
    assert.equal(spec.env, undefined)
  } finally {
    if (original === undefined) delete process.env.DY_STUDIO_PYTHON
    else process.env.DY_STUDIO_PYTHON = original
  }
})

test('the registered Python process exposes only studio tools and answers a local catalog call', () => {
  const spec = registration()
  const requests = [
    { id: 1, method: 'initialize', params: {
      protocolVersion: '2025-11-25', capabilities: {}, clientInfo: { name: 'dsh-test', version: '1' }
    } },
    { method: 'notifications/initialized' },
    { id: 2, method: 'tools/list', params: {} },
    { id: 3, method: 'tools/call', params: { name: 'studio_catalog', arguments: {} } },
    { id: 4, method: 'tools/list', params: {
      _meta: { 'io.modelcontextprotocol/protocolVersion': '2026-07-28' }
    } }
  ]
  const input = requests.map(req => JSON.stringify({ jsonrpc: '2.0', ...req })).join('\n') + '\n'
  const proc = spawnSync(spec.command, spec.args, {
    input, cwd: spec.cwd, encoding: 'utf8', windowsHide: true, timeout: 15000,
    env: { ...process.env, DY_STUDIO_HOME: join(tmpdir(), 'dy-studio-' + randomUUID()) }
  })
  assert.ifError(proc.error)
  assert.equal(proc.status, 0, proc.stderr)
  const replies = proc.stdout.trim().split(/\r?\n/).map(line => JSON.parse(line))
  assert.deepEqual(replies.map(r => r.id), [1, 2, 3, 4])
  assert.ok(replies[0].result.capabilities.tools)
  assert.deepEqual(replies[1].result.tools.map(t => t.name).sort(), exposed.toSorted())
  assert.ok(!replies[2].result.isError)
  assert.match(replies[2].result.content[0].text, /portrait/)
  // DSH negotiates modern MCP. Its SDK requires list caching metadata.
  assert.equal(replies[3].result.cacheScope, 'private')
  assert.equal(replies[3].result.ttlMs, 0)
  assert.deepEqual(replies[3].result.tools, replies[1].result.tools)
})
