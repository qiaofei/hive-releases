// The panel only refers to workspaces returned by Orca. Never accept an executable,
// path, command line or a Lark URL from a form.
import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { readFile, readdir, realpath, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { shifts } from './duty.mjs'
import { launchOnce, locator, workView } from './continuity.mjs'
import { transfer } from './transfer.mjs'
import { syncs } from './sync.mjs'
import { runtimes, exists, machine, policy } from './runtime.mjs'

const bridge = fileURLToPath(new URL('./bridge.py', import.meta.url))
const resolver = fileURLToPath(new URL('./hive_runtime.py', import.meta.url))
const migration = fileURLToPath(new URL('./migration.py', import.meta.url))
const onboarding = fileURLToPath(new URL('./onboarding.py', import.meta.url))
const source = fileURLToPath(new URL('../..', import.meta.url)) // The repository, with the engine this plugin brings.
const stale = '工作区或 Hive 配置已变，请重新选择项目。'
const missing = '页面已过期，请刷新后再操作。'
const refusal = error => ({ ok: false, error: String(error.message).slice(0, 340),
  ...(error.message === stale && { recheck: true }), ...(error.unsure && { unsure: true }),
  ...(error.review && { review: error.review }) })
const interrupted = '没能核实结果，请先查看飞书原单或 Orca 会话，避免重复提交。'
const scopeKey = 'lastWorkspace'
const savedKey = 'savedProjects'
const manifest = new URL('./orca-plugin.json', import.meta.url)
const sessionKey = 'preferredSession'
const presetKey = 'seenPresets'
// The first Hive card for each fixed workbench action. A chat can explicitly choose a preset.
const sessionCards = { inspect: 'assistant', handle: 'assistant', discuss: 'assistant',
  explore: 'manager', develop: 'pm', fix: 'pm', test: 'tester' }

function check(ok, message = missing) {
  if (!ok) throw new Error(message)
}

async function regular(path) {
  return (await realpath(path)) === path && (await stat(path)).isFile()
}

// Group checkouts by the real Git directory, never by a display name or a remote URL.
// A folder without a verified Git root remains usable on its own, but cannot be a sync target.
async function repository(root, row) {
  const result = await command('git', ['rev-parse', '--path-format=absolute', '--git-common-dir', '--show-toplevel', '--abbrev-ref', 'HEAD'], { cwd: root })
  const [common, top, head] = result.out.trimEnd().split('\n')
  const label = (row.branch || '').replace(/^refs\/heads\//, '')
  // An empty repository already has a branch, but no HEAD commit for --abbrev-ref.
  if (!common || !top || await realpath(top) !== root) return { repo: 'folder:' + root, branch: label }
  const branch = result.ok ? head : (await command('git', ['branch', '--show-current'], { cwd: root })).out.trim()
  if (!branch) throw new Error(stale)
  if (branch === 'HEAD' || label && branch !== label) throw new Error(stale)
  return { repo: 'git:' + await realpath(common), branch }
}

// These are choices for the installer only. A checkout without the engine
// can never be selected as a board, used to run a tool or synced to main.
async function uninstalled(row) {
  if (!row?.id || !row.path || !isAbsolute(row.path) || (row.hostId && row.hostId !== 'local')) return
  const path = await realpath(row.path)
  const { repo, branch } = await repository(path, row)
  if (!repo.startsWith('git:') || /^hive\/(?:task|check)-/.test(branch)) return
  const key = createHash('sha256').update(JSON.stringify(['install', row.id, path, repo, branch])).digest('hex')
  return { key, repo, branch, id: row.id, path, name: row.project || row.name || path.split('/').at(-1) }
}

// Detect projects without importing their Python or reading business rows.
// A saved choice applies to just this checkout and this copy of its engine.
async function inspect(row, runtime, approved) {
  if (!row.id || !row.path || !isAbsolute(row.path) || (row.hostId && row.hostId !== 'local')) return
  const root = await realpath(row.path)
  const workflow = join(root, 'workflow')
  const engine = join(workflow, 'engine')
  const config = join(workflow, 'config.toml')
  if (!await regular(config) || !await regular(join(engine, 'wf')) ||
      !await regular(join(engine, 'tools', 'needs-lark.py'))) return
  const location = await repository(root, row)
  const managed = await exists(join(root, policy))
  if (managed && (!location.repo.startsWith('git:') || !await regular(join(root, policy)))) return
  if (!managed && (await readFile(join(engine, 'wf'), 'utf8')).includes('# Hive managed entry v1.')) return
  // Preserve 0.2 fingerprints where Orca named the branch (or this is a plain folder).
  const branch = location.branch && !row.branch ? location.branch : row.branch
  const hash = createHash('sha256').update(JSON.stringify([row.id, root, branch]))
  const engineHash = hash.copy()
  const files = [config, join(engine, 'wf')]
  if (managed) files.push(join(root, policy))
  let configDigest
  for (const dir of [engine, join(engine, 'tools')]) {
    for (const name of (await readdir(dir)).sort()) {
      if (name.endsWith('.py')) files.push(join(dir, name))
    }
  }
  for (const file of files) {
    if (!await regular(file)) return
    const bytes = await readFile(file)
    hash.update(file).update('\0').update(bytes).update('\0')
    if (file === config) configDigest = createHash('sha256').update(bytes).digest('hex')
    else engineHash.update(file).update('\0').update(bytes).update('\0')
    // Before opening the freshly installed board, bind its entire executable
    // fingerprint to the approved plan, including a retained team config.
    if (approved) check(approved[file.slice(root.length + 1)] === createHash('sha256').update(bytes).digest('hex'), stale)
  }
  const shared = managed && await runtime.resolve(root)
  // The saved workspace identity excludes the release. Every action still binds the release.
  const identity = managed && hash.copy().update(location.repo).digest('hex')
  if (managed) {
    hash.update(location.repo).update(shared.id || 'unavailable')
    engineHash.update(shared.id || 'unavailable')
  }
  const version = managed ? shared.engine || '' : await readFile(join(engine, 'VERSION'), 'utf8').catch(() => '')
  return {
    key: hash.digest('hex'), name: row.project || row.name || root.split('/').at(-1),
    ...(managed && { managed: true, identity, runtime: shared }),
    ...location, engineKey: engineHash.digest('hex'), configDigest,
    path: root, version: version.trim().split(' ')[0].slice(0, 24), id: row.id
  }
}

// GUI workers do not always inherit the user's Homebrew / lark-cli paths.
const environment = () => ({ ...process.env,
  PATH: [...new Set([...(process.env.PATH || '').split(delimiter).filter(p =>
    isAbsolute(p) && !(process.platform === 'darwin' && ['/usr/bin', '/bin'].includes(p))),
    join(homedir(), '.local/bin'), '/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin'])].join(delimiter),
  LARKSUITE_CLI_NO_UPDATE_NOTIFIER: '1', LARKSUITE_CLI_NO_SKILLS_NOTIFIER: '1' })

/** Runs a program and tells how it went. It never rejects: what went wrong is in `said`. */
export function command(file, args, { cwd, env, timeout = 30000 } = {}) {
  return new Promise(resolve => execFile(file, args, { cwd, env: { ...environment(), ...env }, encoding: 'utf8', timeout,
    maxBuffer: 16 * 1024 * 1024 }, (err, out, said) => resolve({ ok: !err, out, said: said || err?.message || '' })))
}

export function run(project, input, signal) {
  return new Promise((resolve, reject) => {
    const firstInstall = ['onboard-preview', 'onboard-install'].includes(input.op)
    const managed = project.managed && !firstInstall && input.op !== 'doctor'
    const target = project.runtime?.id || (['duty', 'duty-end'].includes(input.op) ? 'recovery' : null)
    if (managed && !target) return reject(new Error(project.runtime?.error || stale))
    const task = ['work-check', 'work-receipt'].includes(input.op) ? input.booking?.key :
      input.op === 'switch' ? input.name :
      input.op === 'launch' && !input.row && ['handle', 'discuss'].includes(input.action) ? input.form?.task : ''
    const migrating = ['migration-preview', 'migration-apply'].includes(input.op)
    const args = migrating ? [migration, '--worker'] : managed ? [resolver, 'bridge', target, input.op,
      ...(typeof task === 'string' && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(task) ? [task] : [])] : [firstInstall ? onboarding : bridge]
    const child = execFile('python3', ['-IB', ...args], {
      cwd: project.path, env: environment(), encoding: 'utf8', timeout: 105000, maxBuffer: 16 * 1024 * 1024, signal
    }, (err, out) => {
      if (err) {
        const why = err.code === 'ENOENT' ? '找不到 python3，请安装 Python 3.11 或更新版本。'
          : firstInstall ? '未能核对安装结果，请检查工作区并刷新项目列表。'
          : input.op === 'write' ? interrupted : input.op === 'knowledge' ? '未能核实知识库操作，请刷新后核对文件。' : ['configure', 'switch', 'skill-save'].includes(input.op) || input.op.startsWith('duty') ? '没能核实结果，请重新打开设置或刷新核对。' : '读取项目失败或超时，请核对 Python 3.11、Hive 和飞书登录后刷新。'
        return reject(new Error(why))
      }
      try {
        const data = JSON.parse(out)
        if (data.ok !== true) {
          const error = new Error(data.error || '请核对项目后重试。')
          if (input.op === 'launch' && /^[a-f0-9]{24}$/.test(data.review)) error.review = data.review
          return reject(error)
        }
        resolve(data)
      } catch { reject(new Error(input.op === 'write' ? interrupted : input.op === 'knowledge' ? '未能核实知识库操作，请刷新后核对文件。' : '项目返回格式不符，请核对 Hive 版本。')) }
    })
    child.stdin.on('error', () => {}) // execFile reports an early exit through its callback.
    child.stdin.end(JSON.stringify(input))
  })
}

async function orcaCli(args, timeout) {
  const custom = process.env.ORCA_CLI_COMMAND || ''
  const command = isAbsolute(custom) ? custom : process.platform === 'darwin'
    ? '/Applications/Orca.app/Contents/Resources/bin/orca' : 'orca-ide'
  // A refusal exits 1 with its reason in the same JSON.
  const out = await new Promise((resolve, reject) => execFile(command,
    [...args, '--environment', 'local', '--json'], { encoding: 'utf8', timeout, maxBuffer: 8 * 1024 * 1024 },
    (err, text) => err && !text ? reject(err) : resolve(text)))
  const reply = JSON.parse(out)
  if (reply.ok !== true) {
    const data = reply.error?.data
    const found = locator(data)
    const possible = data?.effectsApplied === true || Object.values(found).some(Boolean)
    throw Object.assign(new Error(interrupted), {
      code: reply.error?.code, notStarted: !possible && data?.effectsApplied === false, possible, locator: found
    })
  }
  return reply.result
}

const token = value => typeof value === 'string' && /^[a-z0-9][\w.:/[\]-]{0,99}$/i.test(value)
const short = value => String(value || '').slice(0, 40)

// Keep the workspace default first. A pinned role may use any model Orca still offers.
export async function installed(path) {
  const { agents } = await orcaCli(['agent', 'installed'], 8000)
  return Promise.all(agents.filter(a => token(a.id)).map(async a => {
    const { models } = await orcaCli(['agent', 'models', '--agent', a.id, '--worktree', 'path:' + path], 8000)
      .catch(() => ({ models: [] }))
    const usable = models.filter(m => token(m.id))
    const first = usable.find(m => m.isDefault)
    return { id: a.id, name: short(a.name || a.id), default: a.default === true,
      models: (first ? [first, ...usable.filter(m => m !== first)] : usable).map(m => ({
        id: m.id, name: short(m.label || m.id), efforts: (m.efforts || []).map(e => e.value).filter(token) })) }
  }))
}

// Opens a chat, sends the words and returns its id. False only when Orca says this agent has no chat, so nothing was started.
export async function openChat(path, agent, prompt, model, effort, focus = true) {
  const args = ['agent', 'launch', '--agent', agent, '--worktree', 'path:' + path, '--surface', 'chat', '--prompt', prompt]
  if (focus) args.push('--focus')
  if (model) args.push('--model', model)
  if (effort) args.push('--effort', effort)
  try {
    const { outcome } = await orcaCli(args, 35000)
    const found = locator(outcome)
    if (found.terminal || (found.chat && found.operation)) return found
    if (found.chat) return found.chat
    throw Object.assign(new Error(interrupted), { locator: found })
  } catch (error) {
    if (error.code === 'agent_launch_surface_unavailable' && !error.possible) return false
    throw Object.assign(new Error(error.notStarted ? 'Orca 确认本次未启动，请检查配置。' : interrupted),
      { notStarted: error.notStarted, locator: error.locator })
  }
}

// How a chat is doing and the last thing it said. Empty when this Orca cannot tell.
export async function chatState(id) {
  try {
    const { places } = await orcaCli(['agent', 'show', id], 8000)
    // Resumed sessions can have a completed pane and a second pane still running.
    const place = places.find(p => p.state === 'working') ||
      places.find(p => ['blocked', 'waiting'].includes(p.state)) || places[0]
    return place ? { state: place.state, title: short(place.title), said: String(place.lastAssistantMessage || '').replace(/\s+/g, ' ').slice(0, 160) } : { state: 'closed', said: '' }
  } catch (error) {
    return { state: error.code === 'agent_unknown' ? 'closed' : '', said: '' }
  }
}

// Only these are known to read a typed skill name. Any other agent is pointed at the same file.
function entry(agent, prompt) {
  if (agent === 'codex') return '$hive ' + prompt
  if (['claude', 'claude-agent-teams', 'antigravity'].includes(agent)) return '/hive ' + prompt
  return '我要用 /hive。读 .agents/skills/hive/SKILL.md，照它办理：' + prompt
}

// What to pass to the CLI, or nothing when the pair is not on offer. An effort needs its model named.
// Left at the default, both follow the agent's own settings.
function resolve(agent, { model = '', effort = '' }) {
  const found = agent.models.find(m => m.id === model) || (!model && agent.models[0])
  if (model && !found || effort && !(found && found.efforts.includes(effort))) return
  return { model: model || (effort ? found.id : ''), effort }
}

// Shared rows can choose a model only within the tool in use: the user's own, or the one the
// bundled presets prefer for that role when it is enabled here with that model. Keep
// personal pins separate so that clearing one restores the current preset for that role.
function rolePreset(item, agent) {
  const pair = item.defaults?.[agent]
  if (!token(pair?.model) || !token(pair.effort)) return null
  return { agent, model: pair.model, effort: pair.effort }
}

function roleSettings(items, { agents, session }) {
  const preferred = item => {
    const agent = agents.find(a => a.id === item?.prefer)
    const pair = agent && rolePreset(item, agent.id)
    return pair && resolve(agent, pair) ? agent.id : session.agent
  }
  const lead = items.find(i => i.kind === 'session' && i.cards.includes('tester'))
  return items.map(item => {
    if (item.kind !== 'session' || !item.defaults || item.readonly) return item
    const tool = item.delegated ? lead?.mine?.agent || preferred(lead) : preferred(item)
    // Never offer an unavailable automatic preset. Personal pins and a choice
    // already shown in a launch preview still have to match at dispatch.
    const agent = agents.find(a => a.id === tool)
    const pair = rolePreset(item, tool)
    const team = agent && pair && resolve(agent, pair) ? pair : null
    return { ...item, team, now: item.mine || team }
  })
}

// Separate tool calls for delegated work belong to the session's lead. Only pass validated
// preferences that its own agent can use. Never pass project-defined labels, jobs or instructions.
function delegation(items, agent, card) {
  const hints = []
  for (const item of items) {
    if (item.kind !== 'session' || item.readonly || item.cards.includes(card)) continue
    // Do not append every team's roster to routine prompts. Use the actual launch tool
    // for a one-off override, without ever translating a personal pin across providers.
    if (!item.mine && !(
      (card === 'tester' && item.delegated) ||
      (['pm', 'manager'].includes(card) && ['researcher', 'designer', 'requirements', 'product-review', 'business-analyst'].includes(item.key)) ||
      (['assistant', 'nightwatch', 'project-manager'].includes(card) && ['pm', 'tester', 'product-review', 'approver'].includes(item.key))
    )) continue
    const value = item.mine || rolePreset(item, agent.id)
    if (!value || value.agent !== agent.id || !token(value.model) || value.effort && !token(value.effort) ||
      !resolve(agent, value)) continue
    const cards = item.cards.filter(key => /^[a-zA-Z0-9_-]{1,100}$/.test(key))
    if (cards.length) hints.push(cards.join('/') + ' model=' + value.model + (value.effort ? ' effort=' + value.effort : ''))
  }
  return hints.length ? '\n\n岗位模型偏好（按卡名）：' + hints.join('，') +
    '。仅在原任务已授权且确实需要独立委派时，按当前工具支持的参数使用。保留原有分工、预算和独立复核要求，不为换模型另派人或切换工具。' : ''
}

// The session's model can be borrowed from another role. Identify Skills by actual
// card only, and let the recipient look up its own list at the point of handoff.
async function skillNote(project, cards, task, bundled) {
  const active = cards.filter(card => typeof card === 'string' && /^[a-zA-Z0-9_-]{1,100}$/.test(card))
  if (!active.length) return ''
  const reader = 'workflow/engine/tools/role_skills.py'
  // Projects can update the workbench before syncing their engine.
  // Readers before 15.24.6 have no defaults, and reject the whole library once one is taken away.
  const installed = join(project.path, reader)
  const path = project.managed ? '' : !bundled && await regular(installed).catch(() => false) &&
    (await readFile(installed, 'utf8')).includes('\nDEFAULTS = ')
    ? reader : "'" + join(source, 'template', reader).replaceAll("'", "'\\''") + "' --here"
  const command = project.managed ? '通过本次委托编号运行 role_skills.py' : 'python3 -IB ' + path
  const current = active.includes(task) ? task : 'CARD'
  return '\n\n岗位 Skills（按实际使用的岗位卡，和模型选择无关）：' + active.join('、') +
    '。用到其中一张卡时，用 ' + command + ' ' + current +
    ' 查看清单，最后一项换成实际卡名。仅向确实受派的人传递其本岗查法。' +
    '点名使用须由人明确指定，只对相关岗位转述原话和范围。不得增加派工、权限或预算。'
}

// Models for unattended tasks. Claude's short names follow each new release, so only those are offered.
export async function catalog(agent, path) {
  const { models } = await orcaCli(['agent', 'models', '--agent', agent, '--worktree', 'path:' + path], 8000).catch(() => ({ models: [] }))
  const found = models.filter(m => token(m.id)).map(m => ({ id: m.id, name: short(m.label || m.id),
    efforts: (m.efforts || []).map(e => e.value).filter(token) }))
  if (agent !== 'claude') return found
  const alias = found.filter(m => !m.id.includes('-'))
  const efforts = ['low', 'medium', 'high', 'xhigh', 'max']
  return alias.length ? alias : ['Opus', 'Fable', 'Sonnet', 'Haiku'].map(name => ({ id: name.toLowerCase(), name, efforts }))
}

async function installSource() {
  const { version } = JSON.parse(await readFile(manifest, 'utf8'))
  const { plugins } = await orcaCli(['plugin', 'list'], 5000)
  return detectInstallSource(plugins, version)
}

export function detectInstallSource(plugins, version) {
  const teams = new Set(['local.hive-cli', 'ai-medical-de.hive-cli', 'qiaofei.hive-cli'])
  const enabled = plugins.filter(p => teams.has(p.pluginKey) && p.version === version &&
    ['idle', 'running'].includes(p.status))
  const found = enabled.length === 1 ? enabled : enabled.filter(p => p.status === 'running')
  if (found.length !== 1) return { kind: 'unknown', channel: 'local' }
  const p = found[0]
  const origin = p.isDev ? 'development' : p.source?.kind || 'unknown'
  const kind = origin === 'catalog' ? 'marketplace' : origin
  return { kind, channel: ['marketplace', 'git'].includes(kind) ? 'stable' : 'local', pluginKey: p.pluginKey }
}

export function desk(orca, execute = run, { list = installed, open = openChat, catalogue = catalog, look = chatState,
  home = source, origin = async () => ({ kind: 'unknown', channel: 'stable' }), prepareOnOpen = false } = {}) {
  const runtime = runtimes({ home, exec: command, origin })
  const candidate = (row, approved) => inspect(row, runtime, approved)
  let agy // Asking Antigravity takes several seconds. Once per worker is enough.
  // undefined only when this worker starts. null means a request deliberately
  // invalidated the snapshot (e.g. a write) and needs an explicit refresh.
  let snapshot
  let busy // A promise while a request runs, settled when it is finished.
  // Without Orca's list, offer the two usual ones. agent.launch still has the last word.
  async function choices(path) {
    const found = await list(path).catch(() => [])
    const agents = found.length ? found : [{ id: 'codex', name: 'Codex' }, { id: 'claude', name: 'Claude' }]
    const saved = await orca.storage.get(sessionKey)
    const agent = agents.find(a => a.id === saved?.agent) || agents.find(a => a.default) || agents[0]
    const known = agents.map(({ id, name, models = [] }) => ({ id, name, models }))
    const session = { agent: agent.id, model: '', effort: '' }
    // A saved model or effort that is no longer listed falls back to the agent's own settings.
    if (saved?.agent === agent.id && resolve(known.find(a => a.id === agent.id), saved)) Object.assign(session, saved)
    return { agents: known, session }
  }
  function enabled(input, agents) {
    const agent = agents.find(a => a.id === input.agent)
    check(agent, '这个会话工具没在 Orca 启用，请刷新后重选。')
    const picked = resolve(agent, input)
    check(picked, '这个模型或强度现在选不了，请刷新后重选。')
    return { agent, ...picked }
  }
  async function plan(project, card, input = {}, signal) {
    // A personal edit does not change the workspace fingerprint. Re-read the local rows
    // just before starting, including for duty and main's migration dialog.
    const [{ agents, session }, { items = [], skillCards = [], bundledReader }] = await Promise.all([
      choices(project.path), execute(project, { op: 'sessions' }, signal)
    ])
    const role = card && roleSettings(items, { agents, session }).find(item =>
      item.kind === 'session' && !item.delegated && item.cards.includes(card))
    if (input.action === 'chat' && card) check(role, '此岗位无法直接开启会话，请刷新后重选。')
    const pinned = role?.now
    if (input.once !== true && (pinned || input.pinned)) {
      check(pinned && (!input.agent || ['agent', 'model', 'effort'].every(k => (input[k] || '') === pinned[k])),
        '岗位模型已变，请刷新工作台后核对。')
    }
    const pick = enabled(input.once === true || input.agent ? input : pinned || session, agents)
    // A manual model choice identifies the pin to verify, not who will receive the task.
    const taskCard = input.action === 'chat' ? input.taskCard ?? card : card
    const text = input.action === 'chat' && typeof input.form?.text === 'string'
      ? input.form.text.trim().replace(/^[/$]hive\s+/i, '') : ''
    // Only a complete query may skip the lost-receipt record. A memo is a write, even when handled directly.
    const query = text.replace(/[？?。!！]+$/, '').trimEnd()
    const readOnly = ['inspect', 'discuss'].includes(input.action) ||
      /^(?:检查|盘点|查看)项目知识库$/.test(query) ||
      /^(?:查进度|进度|开发完了吗|能否开工|看待办)(?:\s*(?:NO\.\d+|(?:bug\s*)?#?\d+|(?:DB|DY|R)-\d+)|\s+[\w.-]+)?$/i.test(query) ||
      /^(?:查岗位(?:\s+[\w\p{Script=Han}-]+)?|谁负责值班|PR\s*审批人归谁管|查?工作进展|Hive\s*现在在做什么|哪些中断了|交接单)$/iu.test(query)
    const direct = readOnly || /^记一下/.test(text)
    const models = direct || taskCard === 'setup' ? '' : delegation(items, pick.agent, taskCard)
    const skills = direct ? '' : await skillNote(project, skillCards, input.action === 'chat' ? input.taskCard : card, bundledReader)
    return { ...pick, note: models + skills, readOnly }
  }
  async function workspaces() {
    const { workspaces, truncated } = await orca.host.call('workspace.list', {})
    const usable = workspaces.filter(w => !w.hostId || w.hostId === 'local')
    return { usable, truncated }
  }
  // Where a recorded session lives, and how to show it again.
  const visit = {
    find: async home => {
      const real = path => realpath(path).catch(() => path)
      const target = await real(home)
      const { usable } = await workspaces()
      const paths = await Promise.all(usable.map(w => real(w.path)))
      const found = usable[paths.indexOf(target)]
      return found && { id: found.id, name: short(found.name || found.project || home.split('/').at(-1)) }
    },
    open: ({ id }) => orca.host.call('workspace.open', { workspaceId: id }),
    // Orca refuses a terminal that is gone.
    focus: terminalId => orca.host.call('terminal.focus', { terminalId }).then(() => true, () => false),
    resume: async ({ id }, agent, sessionId) =>
      (await orca.host.call('agent.resume', { workspaceId: id, agent, sessionId }).catch(() => null))?.terminalId
  }
  async function lookup(id, approved) {
    const { usable } = await workspaces()
    const found = usable.find(w => w.id === id)
    const project = found && await candidate(found, approved).catch(() => null)
    check(project, stale)
    return project
  }
  async function current(id, key) {
    const project = await lookup(id)
    check(project.key === key, stale)
    return project
  }

  /** Keep the launch receipt separate from the prompt and the agent’s words. */
  async function start(project, agent, prompt, model, effort, ...quiet) {
    const chat = await open(project.path, agent.id, prompt, model, effort, ...quiet)
    if (chat) return typeof chat === 'object' ? { ...chat, chat: chat.chat || false } : { chat }
    // Terminal launches cannot carry these chat arguments.
    if (model || effort) throw Object.assign(new Error('此工具无法按指定模型打开对话。请更换工具，或改用默认模型和强度。'), { notStarted: true })
    const { terminalId } = await orca.host.call('agent.launch', {
      workspaceId: project.id, agent: agent.id, prompt
    }).catch(() => { throw new Error(interrupted) })
    check(terminalId, interrupted)
    if (!quiet.length) await orca.host.call('terminal.focus', { terminalId }).catch(() => null)
    return { chat: false, terminal: terminalId }
  }
  /** Settles the tool this person picked for new sessions, and returns what opens one with the given words. */
  async function usual(project, card, ...quiet) {
    const { agent, model, effort, note } = await plan(project, card)
    await current(project.id, project.key)
    const context = await runtime.session(project)
    return async words => ({ agent: agent.name, chat: (await start(project, agent, entry(agent.id, words + note + context), model, effort, ...quiet)).chat })
  }
  // A shift opens behind whatever the person is doing.
  const duty = shifts({ storage: orca.storage, current, execute, look, launch: project => usual(project, 'nightwatch', false) })
  const saved = async () => await orca.storage.get(savedKey) || []
  const recordOf = ({ repo, id, key, name, branch, path, identity }) =>
    ({ repo, id, key, name, branch, path, ...(identity && { identity }) })
  async function remember(project) {
    const records = [...await saved()]
    const index = records.findIndex(p => p.repo === project.repo)
    const { key, name } = project
    if (records[index]?.key !== key || records[index].name !== name) {
      records[index < 0 ? records.length : index] = recordOf(project)
      await orca.storage.set(savedKey, records)
    }
    await orca.storage.set(scopeKey, key)
  }
  // A local edit or sync changes the fingerprint. Never reuse a board snapshot across it.
  async function moved(old, fresh) {
    if (await orca.storage.get(scopeKey) !== old) return
    snapshot = null
    const record = (await saved()).find(p => p.key === old)
    check(record, stale)
    const project = await current(record.id, fresh)
    check(project.repo === record.repo, stale)
    await remember(project)
  }
  const sync = syncs({ storage: orca.storage, home, exec: command, moved,
    projects: async selected => {
      if (!selected.repo.startsWith('git:')) return []
      const rows = (await workspaces()).usable.filter(w => !w.branch || /^(refs\/heads\/)?main$/.test(w.branch))
      const mains = await Promise.all(rows.map(w => candidate(w).catch(() => null)))
      return mains.filter(p => p?.repo === selected.repo && p.branch === 'main')
    },
    open: project => orca.host.call('workspace.open', { workspaceId: project.id }),
    talk: async (project, words) => (await usual(project, 'setup'))(words) })

  async function syncSelected(input) {
    const selected = await current(input.id, input.key)
    check(await orca.storage.get(scopeKey) === selected.key, stale)
    check(!selected.managed, '共享引擎由插件更新，项目无需同步到 main。')
    return sync(input, selected)
  }

  // Remember the preset each personal value was set against, and say when the preset has moved since.
  async function compare(path, config, seen = [], tools) {
    if (!config?.items) return config
    if (config.items.some(item => item.kind === 'session' && item.defaults)) {
      config.items = roleSettings(config.items, tools || await choices(path))
    }
    const all = await orca.storage.get(presetKey) || {}
    const known = all[path] || {}
    const next = {}
    for (const item of config.items) {
      if (item.mine == null) continue
      const team = JSON.stringify(item.team)
      // Switching the default tool changes the matching preset, not the team's policy.
      const changedTool = item.kind === 'session' && known[item.id] &&
        JSON.parse(known[item.id])?.agent !== item.team?.agent
      next[item.id] = seen.includes(item.id) || changedTool ? team : known[item.id] ?? team
      if (next[item.id] !== team) item.was = JSON.parse(next[item.id])
    }
    // Rows of a vendor that is out of the order right now are not listed. Keep what is known about them.
    const listed = new Set(config.items.map(item => item.id))
    for (const [name, value] of Object.entries(known)) if (!listed.has(name)) next[name] = value
    if (JSON.stringify(next) !== JSON.stringify(known)) await orca.storage.set(presetKey, { ...all, [path]: next })
    return config
  }

  async function readBoard(id, key, choose, signal) {
    snapshot = null
    const project = await current(id, key)
    check(choose || await orca.storage.get(scopeKey) === key, stale)
    const data = await execute(project, { op: 'board' }, signal)
    check(!signal?.aborted)
    await current(id, key)
    // Keep large text in the worker. Only the selected row crosses the frame boundary.
    const rows = new Map(data.rows.map(row => [row.key, row]))
    const board = { ...data, rows: data.rows.map(({ fields, ...row }) => row) }
    if (board.work && Buffer.byteLength(JSON.stringify(board)) >= 950000) {
      board.work = { deferred: true, rows: [], warnings: ['清单过大，请单独刷新本机进展。'] }
    }
    check(rows.size === data.rows.length && Buffer.byteLength(JSON.stringify(board)) < 950000,
      '项目清单过大，请先在飞书查看。')
    if (choose) await remember(project)
    snapshot = { project, rows, scope: data.scope, local: data.local || [],
      observed: data.scope ? { scope: true, complete: data.tablesComplete === true } : null }
    return board
  }

  async function handle(input, signal) {
    const { op, key, id } = input
    if (op.startsWith('preferences-')) {
      return transfer(input, { storage: orca.storage, recordOf, projects: async () => {
        const { usable } = await workspaces()
        return (await Promise.all(usable.map(w => candidate(w).catch(() => null)))).filter(Boolean)
      } })
    }
    if (op === 'projects') {
      // Even a machine with no open managed checkout can use the terminal after opening Hive once.
      const [issues, { usable, truncated }] = await Promise.all([machine(command), workspaces()])
      const opening = prepareOnOpen && !issues.length && runtime.prepare()
      const active = await orca.host.call('workspace.readContext', {}).catch(() => null)
      const found = await Promise.all(usable.map(w => candidate(w).catch(() => null)))
      const projects = found.filter(Boolean)
      const installable = (await Promise.all(usable.filter((_, i) => !found[i])
        .map(w => uninstalled(w).catch(() => null)))).filter(Boolean)
      projects.sort((a, b) => Number(b.id === active?.workspaceId) - Number(a.id === active?.workspaceId) ||
        a.name.localeCompare(b.name) || a.path.length - b.path.length)
      let selected = await orca.storage.get(scopeKey)
      const previous = await saved()
      let changed = false
      const records = previous.map(record => {
        const fresh = record.identity && projects.find(p => record.identity === p.identity && record.repo === p.repo &&
          record.path === p.path && record.id === p.id && record.branch === p.branch)
        if (!fresh || record.key === fresh.key) return record
        if (selected === record.key) {
          selected = fresh.key
          snapshot = null
        }
        changed = true
        return recordOf(fresh)
      })
      if (changed) {
        await orca.storage.set(savedKey, records)
        if (selected) await orca.storage.set(scopeKey, selected)
      }
      const last = projects.find(p => p.key === selected)
      // 0.2 stored just the last fingerprint. Migrate only an exact match.
      if (last && !(await saved()).some(p => p.key === selected)) await remember(last)
      const { version: pluginVersion } = JSON.parse(await readFile(manifest, 'utf8'))
      if (opening && (await opening).error) issues.push((await opening).error)
      return { projects, installable, truncated, pluginVersion, saved: await saved(), selected: last?.key || null, issues }
    }
    if (op === 'onboard-preview' || op === 'onboard-install') {
      const applying = op === 'onboard-install'
      if (applying) check(input.confirm === true && /^[0-9a-f]{64}$/.test(input.stamp))
      const row = (await workspaces()).usable.find(w => w.id === id)
      const project = await uninstalled(row).catch(() => null)
      check(project && project.key === key, stale)
      check(!await candidate(row).catch(() => null), stale)
      check(!signal?.aborted)
      const result = await execute(project, { op, branch: project.branch, repo: project.repo, directory: input.directory,
        reference: input.reference, ui: input.ui,
        ...(input.managed === true && { managed: true, channel: (await runtime.source()).channel || 'stable' }),
        ...(applying && { confirm: true, stamp: input.stamp }) }, applying ? undefined : signal)
      if (!applying) return result
      const fresh = await lookup(id, result.approved || {})
      check(fresh.path === project.path && fresh.repo === project.repo && fresh.branch === project.branch, stale)
      return { project: fresh }
    }
    if (op === 'migration-preview' || op === 'migration-apply') {
      const project = await current(id, key)
      check(!project.managed && project.repo.startsWith('git:') && await orca.storage.get(scopeKey) === key, stale)
      const applying = op === 'migration-apply'
      if (applying) check(input.confirm === true && /^[a-f0-9]{64}$/.test(input.stamp))
      const result = await execute(project, { op, repo: project.repo, branch: project.branch,
        ...(applying && { stamp: input.stamp, confirm: true, channel: (await runtime.source()).channel || 'stable' })
      }, applying ? undefined : signal)
      if (!applying) return result
      snapshot = null
      const fresh = await lookup(id)
      check(fresh.managed && fresh.repo === project.repo && fresh.path === project.path &&
        fresh.branch === project.branch && fresh.configDigest === project.configDigest && fresh.runtime.id, stale)
      await remember(fresh)
      return { project: fresh, changed: result.changed }
    }
    if (op === 'runtime-change') {
      const project = await current(id, key)
      check(project.managed && project.runtime.id && await orca.storage.get(scopeKey) === key, stale)
      check(input.confirm === true && ['rollback', 'follow'].includes(input.action))
      await runtime.admin(project.path, 'project', input.action, project.runtime.id)
      snapshot = null
      const fresh = await lookup(id)
      check(fresh.identity === project.identity, stale)
      await remember(fresh)
      return { project: fresh }
    }
    if (op === 'preference') {
      enabled(input, (await choices((await current(id, key)).path)).agents)
      await orca.storage.set(sessionKey, { agent: input.agent, model: input.model || '', effort: input.effort || '' })
      return {}
    }
    if (op === 'development') {
      check(input.confirm === true)
      const project = await current(id, key)
      const records = [...await saved()]
      const index = records.findIndex(p => p.key === input.previous && p.repo === project.repo)
      check(index >= 0 && !records.some(p => p.key === key) && await orca.storage.get(scopeKey) !== input.previous, stale)
      records[index] = recordOf(project)
      await orca.storage.set(savedKey, records)
      return { saved: records }
    }
    if (op === 'forget') {
      const records = await saved()
      check(records.some(p => p.key === key))
      const remaining = records.filter(p => p.key !== key)
      await orca.storage.set(savedKey, remaining)
      if (await orca.storage.get(scopeKey) === key) {
        snapshot = null
        await orca.storage.delete(scopeKey)
      }
      return { saved: remaining }
    }
    if (op === 'board') {
      const { path } = await current(id, key)
      const [board, tools] = await Promise.all([readBoard(id, key, input.choose === true, signal), choices(path)])
      return { ...board, ...tools, sessionCards, config: await compare(path, board.config, [], tools) }
    }
    if (['work', 'work-detail', 'work-reclaim', 'work-open'].includes(op)) {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key && !signal?.aborted, stale)
      return workView(input, {
        execute: (args, token) => execute(project, args, token), look, visit, signal,
        verify: async () => {
          await current(id, key)
          check(await orca.storage.get(scopeKey) === key, stale)
        }
      })
    }
    if (op === 'config' || op === 'keep') {
      const project = await current(id, key)
      const config = await execute(project, { op: 'config' }, signal)
      return { config: await compare(project.path, config, op === 'keep' ? [input.item] : []) }
    }
    if (op === 'knowledge') {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key, stale)
      const { action, topic, stamp, directory, reference, ui, enabled: routine, careStamp,
        source, title, owner, status, overview, confirm } = input
      const writing = ['init', 'fill', 'use', 'set', 'overview', 'routine'].includes(action)
      check(!signal?.aborted && (writing ? confirm === true : action === 'check' || action === 'show'))
      const response = await execute(project, { op, action, topic, stamp, directory, reference, ui, enabled: routine, careStamp,
        source, title, owner, status, overview, confirm },
        writing ? undefined : signal)
      await current(id, key)
      return response
    }
    if (op === 'skills' || op === 'skill-read' || op === 'skill-save') {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key, stale)
      if (op === 'skills') return execute(project, { op }, signal)
      if (op === 'skill-read') return execute(project, { op, stamp: input.stamp, skill: input.skill }, signal)
      check(input.confirm === true && !signal?.aborted)
      return execute(project, { op, confirm: true, stamp: input.stamp, change: input.change })
    }
    if (op === 'configure' || op === 'switch') {
      check(input.confirm === true)
      const project = await current(id, key)
      if (op === 'switch') return execute(project, { op, name: input.name })
      const team = input.team === true
      check(await orca.storage.get(scopeKey) === key, stale)
      const pins = input.changes?.filter(c => c?.id?.startsWith('session/') && c.value != null)
      const tools = pins?.length ? await choices(project.path) : null
      if (tools) {
        for (const { value } of pins) {
          check(token(value.agent) && token(value.model) && (value.effort === '' || token(value.effort)), '请选好工具、模型和强度。')
          enabled(value, tools.agents)
        }
        await current(id, key)
      }
      const config = await execute(project, { op, stamp: input.stamp, changes: input.changes, ...(team && { team }) })
      const result = { config: await compare(project.path, config, input.changes.map(change => change.id), tools) }
      if (team) {
        const fresh = await lookup(id)
        check(fresh.repo === project.repo && fresh.engineKey === project.engineKey &&
          fresh.branch === project.branch && fresh.configDigest === config.teamDigest, stale)
        await moved(key, fresh.key)
        result.project = fresh
      }
      return result
    }
    check(op === 'detail' || (op === 'write' || op === 'launch') && input.confirm === true)
    // Orca can reap the idle worker while keeping the HTML panel alive. Only
    // re-read a previously selected workspace. The panel's original scope and
    // row digest must still match, including for an already open form.
    if (snapshot === undefined) await readBoard(id, key, false, signal)
    check(snapshot && snapshot.project.key === key && snapshot.scope === input.scope)
    const row = input.row && snapshot.rows.get(input.row)
    if (op === 'detail') {
      check(row)
      return { fields: row.fields }
    }
    const project = await current(snapshot.project.id, key)
    check(!signal?.aborted)
    const action = input.action
    const request = { op, scope: snapshot.scope, row: row?.key, source: row?.table, action, form: input.form || {} }
    if (op === 'write') {
      check(snapshot.scope && (input.row ? row?.actions.includes(action) :
        ['todo', 'idea', 'bug', 'question'].includes(action)))
      // Single use, including an interrupted write. Never retry a mutation on its own.
      snapshot = null
      return execute(project, request)
    }
    if (input.row) check(row?.intents.includes(action))
    else if (action === 'handle' || action === 'discuss') {
      const { task } = request.form
      check(task && snapshot.local.some(line => line.split(/\s/, 1)[0] === task), stale)
    } else check(action === 'chat')
    const card = action === 'chat' ? input.card : sessionCards[action]
    const { agent, model, effort, note, readOnly } = await plan(project, card, input, signal)
    const context = await runtime.session(project, !input.row && ['handle', 'discuss'].includes(action) ? request.form.task : null)
    const result = await execute(project, request, signal)
    const { booking } = result
    if (!['chat', 'discuss', 'inspect'].includes(action)) {
      check(/^desk-[a-f0-9]{20}$/.test(booking?.key) && /^[a-f0-9]{12}\.1$/.test(booking.rev),
        '未取得有效委托编号，本次未发出。请先核对「进行中」和插件版本。')
    }
    const prompt = entry(agent.id, result.prompt + note + context)
    const chat = await launchOnce({
      booking, free: action === 'chat' && !readOnly, execute: args => execute(project, args),
      verify: async () => {
        await current(project.id, key)
        check(await orca.storage.get(scopeKey) === key && !signal?.aborted && result.prompt)
      },
      start: () => start(project, agent, prompt, model, effort)
    })
    if (action === 'handle') return { tracked: !!booking, message: '已将这条任务交给助理，请在 ' + agent.name + (chat ? ' 会话' : ' 终端') + '查看进展。' }
    return { tracked: !!booking, message: chat
      ? '已打开 ' + agent.name + ' 对话，发出了「' + prompt.split('\n')[0].slice(0, 60) + '」。'
      : agent.name + ' 不支持 chat，已在终端里开始。' }
  }

  async function offer({ id, key, vendor }) {
    try {
      check(['claude', 'codex', 'gemini'].includes(vendor))
      const project = await current(id, key)
      if (vendor !== 'gemini') return { ok: true, models: await catalogue(vendor, project.path) }
      agy ||= execute(project, { op: 'agy-models' })
      return { ok: true, models: (await agy).models }
    } catch (error) {
      agy = undefined
      return { ok: false, error: String(error.message).slice(0, 340) }
    }
  }

  return async (input, { signal } = {}) => {
    // Diagnosis is independent of the Lark board, the model list and the write queue.
    if (input?.op === 'environment') {
      try {
        const issues = await machine(command)
        if (issues.length || !input.id) return { ok: true, issues, install: await runtime.source() }
        if (input.probeOnly === true) {
          const row = (await workspaces()).usable.find(w => w.id === input.id)
          const project = await uninstalled(row)
          check(project?.key && project.key === input.key, stale)
          const diagnosis = await run(project, { op: 'doctor', online: false }, signal)
          check((await uninstalled(row))?.key === project.key, stale)
          return { ok: true, ...diagnosis }
        }
        const project = await current(input.id, input.key)
        const retry = input.retry === true
        const selected = await orca.storage.get(scopeKey) === project.key
        const observed = !retry && snapshot?.project.key === project.key ? snapshot.observed : null
        const info = await runtime.report(project, retry)
        const diagnosis = await run(project, { op: 'doctor', observed, online: selected && retry,
          ...(project.managed && { runtime: info }) }, signal)
        const fresh = await lookup(input.id)
        check(project.key === fresh.key || project.managed && project.identity === fresh.identity, stale)
        return { ok: true, ...diagnosis, info, reload: fresh.key !== project.key }
      } catch (error) { return refusal(error) }
    }
    // Slow and touches nothing here, so it does not hold up the rest.
    if (input?.op === 'models') return offer(input)
    // On this machine only. The switch must answer while the board is being read from Lark.
    if (String(input?.op).startsWith('duty')) return duty(input)
    // Opening a row waits its turn: the first one after an idle spell re-reads
    // the whole board. Everything else is refused, so a write can never queue up.
    while (busy && ['detail', 'work-detail', 'work', 'sync'].includes(input?.op)) await busy
    if (input?.op === 'sync') {
      try { return await syncSelected(input) }
      catch (error) { return refusal(error) }
    }
    if (busy) return { ok: false, error: '正在处理上一项，请稍候。' }
    let done
    busy = new Promise(resolve => { done = resolve })
    try {
      check(input && typeof input.op === 'string')
      if (input.op.startsWith('sync')) return await syncSelected(input)
      return { ok: true, ...await handle(input, signal) }
    } catch (error) {
      return refusal(error)
    } finally {
      busy = undefined
      done()
    }
  }
}

export default function activate(orca) {
  orca.panels.handle('hive.cli', desk(orca, run, { origin: installSource, prepareOnOpen: true }))
}
