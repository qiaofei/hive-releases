// One local handover between Orca installations. No credential, approval, duty,
// row, chat, draft, model transcript or sync state crosses the storage boundary.
import { createHash, randomUUID } from 'node:crypto'
import { lstat, mkdir, readFile, realpath, rename, rm, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'

const sum = data => createHash('sha256').update(JSON.stringify(data)).digest('hex')
const marker = p => sum([p.repo, p.id, p.path, p.branch, p.identity || p.key])
const stopped = '个人设置或工作区已变化，请重新预览。'
const unavailable = '未找到可用的本机备份。请先在原安装中保留个人设置。'

function preference(value) {
  const valid = v => typeof v === 'string' && /^[a-z0-9][\w.:[\]/-]{0,99}$/i.test(v)
  return valid(value?.agent) ? {
    agent: value.agent, model: valid(value.model) ? value.model : '', effort: valid(value.effort) ? value.effort : ''
  } : null
}

export async function transfer(input, { storage, projects, recordOf }) {
  const { op, confirm } = input
  const dir = join(await realpath(homedir()), '.local/share/hive')
  const file = join(dir, 'preferences-v1.json')
  const [saved, scope, preset] = await Promise.all(['savedProjects', 'lastWorkspace', 'preferredSession'].map(k => storage.get(k)))
  const existing = saved || []
  if (op === 'preferences-export' && confirm === true) {
    const current = existing.find(p => p.key === scope)
    const data = { schema: 1, savedProjects: existing.map(marker), lastWorkspace: current ? marker(current) : null,
      preferredSession: preference(preset), at: new Date().toISOString() }
    if (!data.savedProjects.length && !data.preferredSession) throw new Error('当前安装没有需要保留的项目或偏好。')
    await mkdir(dir, { mode: 0o700, recursive: true })
    if (await realpath(dir) !== dir) throw new Error('请核对本机 Hive 数据目录。')
    const tmp = join(dir, '.prefs-' + randomUUID())
    try {
      await writeFile(tmp, JSON.stringify(data), { flag: 'wx', mode: 0o600 })
      await rename(tmp, file)
    } finally { await rm(tmp, { force: true }) }
    return { count: existing.length, at: data.at }
  }
  if (!['preferences-preview', 'preferences-import'].includes(op)) throw new Error(stopped)
  let data
  try {
    const meta = await lstat(file)
    if (!meta.isFile() || meta.size > 512000 || await realpath(file) !== file || meta.mode & 0o077) throw Error()
    data = JSON.parse(await readFile(file, 'utf8'))
    if (data?.schema !== 1 || !Array.isArray(data.savedProjects) ||
      !data.savedProjects.every(k => typeof k === 'string' && /^[a-f0-9]{64}$/.test(k))) throw Error()
  } catch { throw new Error(unavailable) }
  // Match fresh Orca workspaces. Never run or remember a path from the backup.
  const candidates = await projects()
  const known = new Set(existing.map(p => p.repo))
  const found = []
  for (const id of data.savedProjects) {
    const p = candidates.find(item => marker(item) === id)
    if (!p || known.has(p.repo)) continue
    known.add(p.repo)
    found.push(recordOf(p))
  }
  const savedSession = !preset && preference(data.preferredSession)
  const selected = !scope && found.find(p => marker(p) === data.lastWorkspace)
  const stamp = sum([data, existing, scope, preset, found])
  if (op === 'preferences-preview') return {
    projects: found.map(p => ({ name: p.name, branch: p.branch, path: p.path })),
    skipped: data.savedProjects.length - found.length, preference: !!savedSession, stamp
  }
  if (confirm !== true || !stamp || input.stamp !== stamp) throw new Error(stopped)
  if (found.length) await storage.set('savedProjects', [...existing, ...found])
  if (savedSession) await storage.set('preferredSession', savedSession)
  if (selected) await storage.set('lastWorkspace', selected.key)
  return { count: found.length }
}
