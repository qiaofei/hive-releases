// The panel only refers to workspaces returned by Orca. Never accept an executable,
// path, command line or a Lark URL from a form. The one path that comes back is checked against the shift's own report.
import { execFile } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { readFile, readdir, realpath, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, dirname, isAbsolute, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'
import { shifts } from './duty.mjs'
import { workflows } from './flow.mjs'
import { notebook } from './notebook.mjs'
import { goBack, launchOnce, locator, presence, workView } from './continuity.mjs'
import { transfer } from './transfer.mjs'
import { syncs } from './sync.mjs'
import { afterUpgrade } from './impact.mjs'
import { adaptations, response as upgradeResponse, workRow } from './adaptation.mjs'
import { runtimes, exists, machine, policy } from './runtime.mjs'

const bridge = fileURLToPath(new URL('./bridge.py', import.meta.url))
const resolver = fileURLToPath(new URL('./hive_runtime.py', import.meta.url))
const migration = fileURLToPath(new URL('./migration.py', import.meta.url))
const onboarding = fileURLToPath(new URL('./onboarding.py', import.meta.url))
const source = fileURLToPath(new URL('../..', import.meta.url)) // The repository, with the engine this plugin brings.
const stale = '这个项目的 Hive 配置或版本刚变了。'
const missing = '页面过期了，请刷新后再试。'
const refusal = error => ({ ok: false, error: String(error.message).replace(/ ?job:desk-[0-9a-f]{20}/g, '').slice(0, 340),
  ...(error.recheck && { recheck: true }), ...(error.unsure && { unsure: true }),
  ...(error.changed && { changed: true }), ...(error.review && { review: error.review }) })
const interrupted = '没能确认办没办成。先看一眼飞书原单或 Orca 会话，避免重复提交。'
const scopeKey = 'lastWorkspace'
const savedKey = 'savedProjects'
const manifest = new URL('./orca-plugin.json', import.meta.url)
const sessionKey = 'preferredSession'
const presetKey = 'seenPresets'
const recentKey = 'recentChats'
const opening = '项目助理，只讨论，不执行。我还没说要聊什么：先别读资料、别运行命令，只用一句话问我。等我说了，再只读查和它有关的部分。'
// The first Hive card for each fixed workbench action. A chat can explicitly choose a preset.
const sessionCards = { inspect: 'assistant', handle: 'assistant', discuss: 'assistant',
  explore: 'manager', develop: 'pm', fix: 'pm', test: 'tester' }

function check(ok, message = missing) {
  if (!ok) throw Object.assign(new Error(message), { recheck: message === stale })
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
  const taskCopy = location.repo.startsWith('git:') && dirname(root) === dirname(location.repo.slice(4)) + '.wt'
  return {
    key: hash.digest('hex'), name: row.project || row.name || root.split('/').at(-1),
    ...(taskCopy && { taskCopy: true }),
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
    // Local Work belongs to the plugin ledger. An older pinned engine must not interpret new commands.
    const localWork = input.op === 'work-detail' && /^(?:W-[a-f0-9]{12}|night:[0-9a-f]{16}(?:\/D[BY]-\d+)?)$/.test(input.workId)
    const managed = project.managed && !firstInstall && !localWork && !['doctor', 'flow', 'flow-rows'].includes(input.op)
    const recovery = ['duty', 'duty-end', 'goal', 'goal-show', 'goal-pause', 'goal-close'].includes(input.op)
    const target = project.runtime?.id || (recovery ? 'recovery' : null)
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
          : ['write', 'work-answer', 'work-drop'].includes(input.op) ? interrupted : input.op === 'knowledge' ? '未能核实知识库操作，请刷新后核对文件。' : ['configure', 'switch', 'skill-save'].includes(input.op) || input.op.startsWith('duty') ? '没能核实结果，请重新打开设置或刷新核对。' : '读取项目失败或超时，请核对 Python 3.11、Hive 和飞书登录后刷新。'
        return reject(Object.assign(new Error(why), { unsure: why === interrupted }))
      }
      try {
        const data = JSON.parse(out)
        if (data.ok !== true) {
          const error = new Error(data.error || '请核对项目后重试。')
          if (input.op === 'launch' && /^[a-f0-9]{24}$/.test(data.review)) error.review = data.review
          return reject(Object.assign(error, { changed: data.changed === true, unsure: data.unsure === true }))
        }
        resolve(data)
      } catch { reject(Object.assign(new Error(input.op === 'write' ? interrupted : input.op === 'knowledge' ? '未能核实知识库操作，请刷新后核对文件。' : '项目返回格式不符，请核对 Hive 版本。'), { unsure: input.op === 'write' })) }
    })
    child.stdin.on('error', () => {}) // execFile reports an early exit through its callback.
    child.stdin.end(JSON.stringify(input))
  })
}

function orcaCommand() {
  const custom = process.env.ORCA_CLI_COMMAND || ''
  return isAbsolute(custom) ? custom : process.platform === 'darwin'
    ? '/Applications/Orca.app/Contents/Resources/bin/orca' : 'orca-ide'
}

async function orcaCli(args, timeout) {
  const command = orcaCommand()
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

/** Brings a file of the project up in a tab of its own, beside the panel. */
const openFile = (home, file) => orcaCli(['file', 'open', '--path', file, '--worktree', 'path:' + home, '--focus'], 10000)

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

// A page from the project runs in the person's own browser, never inside this panel.
const openPage = path => command(process.platform === 'darwin' ? 'open' : 'xdg-open', [path], { timeout: 10000 })

// A partial, working or unknown turn does not count as a review.
async function upgradeReply(chat) {
  const value = await orcaCli(['agent', 'read', chat, '--limit', '4'], 10000)
  return upgradeResponse(value, chat)
}

// The first line the person wrote after the opening words. Empty until then.
// Orca gives the newest 100 entries at most. In a longer chat the opening is gone, and the earliest line left has to do.
export async function chatTopic(chat) {
  const { entries, limited } = await orcaCli(['agent', 'read', chat, '--limit', '100'], 3000)
  const said = entries.filter(e => e.kind === 'message' && e.role === 'user').map(e => String(e.text || '').trim())
  const start = said.findIndex(text => text.includes(opening))
  return start < 0 && !limited ? '' : short(said[start + 1]?.split('\n')[0].replace(/\s+/g, ' '))
}

// How a chat is doing, the last thing it said and the workspace it is open in. Empty when this Orca cannot tell.
export async function chatState(id) {
  try {
    const { places } = await orcaCli(['agent', 'show', id], 8000)
    // Resumed sessions can have a completed pane and a second pane still running.
    const place = places.find(p => p.state === 'working') ||
      places.find(p => ['blocked', 'waiting'].includes(p.state)) || places[0]
    return place ? { state: place.state, title: short(place.title), home: place.worktreeId, said: String(place.lastAssistantMessage || '').replace(/\s+/g, ' ').slice(0, 160) } : { state: 'closed', said: '' }
  } catch (error) {
    return { state: error.code === 'agent_unknown' ? 'closed' : '', said: '' }
  }
}

// Orca's CLI has no command for a chat's tab, but ships the client that can ask for it. Without a workspace, the tab of
// a closed chat comes back, as from Orca's history. That does not turn the window to it, so once the workspace is open,
// a second call with that workspace selects the tab. Twice, because a window still on its way to the workspace drops
// the first one and says nothing. Returns the workspace, or nothing when this Orca cannot, so no step may rely on it alone.
const ask = `const { RuntimeClient } = require(process.argv[1])
const [sessionId, home] = process.argv.slice(2)
const orca = new RuntimeClient(undefined, 8000, null, null)
const select = () => orca.call('session.tabs.activate', { worktree: 'id:' + home, tabId: 'agent-session:' + sessionId })
const asked = home ? select().then(() => new Promise(done => setTimeout(done, 600))).then(select)
  : orca.call('agentSession.reveal', { sessionId })
asked.then(({ result }) => {
  if (!home && result.ok !== true) throw new Error(result.refusal?.code)
  process.stdout.write(home || result.workspaceId)
}).catch(error => { console.error(error.message); process.exitCode = 1 })`
export async function showChat(id, home = '') {
  const resources = join(dirname(await realpath(orcaCommand()).catch(() => '/')), '..')
  const { ok, out } = await command(join(resources, '../MacOS/Orca'),
    ['-e', ask, join(resources, 'app.asar.unpacked/out/cli/runtime/client.js'), id.replace(/^orca_session_id:/, ''), home],
    { env: { ...process.env, ELECTRON_RUN_AS_NODE: '1', NODE_OPTIONS: '' }, timeout: 10000 })
  return ok ? out : ''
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

// Only pass preferences the actual session tool can use, never project-defined
// labels, jobs or instructions. A suggested model is not a dispatch or a grant.
function delegation(items, agent, card) {
  const hints = []
  for (const item of items) {
    if (item.kind !== 'session' || item.readonly || item.cards.includes(card)) continue
    // Do not append every team's roster to routine prompts. Use the actual launch tool
    // for a one-off override, without ever translating a personal pin across providers.
    if (!item.mine && !(
      (card === 'tester' && item.delegated) ||
      (['pm', 'manager'].includes(card) && ['researcher', 'designer', 'requirements', 'product-review', 'business-analyst'].includes(item.key)) ||
      (['assistant', 'project-manager'].includes(card) && ['researcher', 'requirements', 'designer'].includes(item.key)) ||
      (['assistant', 'project-manager'].includes(card) && ['pm', 'tester', 'product-review', 'approver'].includes(item.key))
    )) continue
    const value = item.mine || rolePreset(item, agent.id)
    if (!value || value.agent !== agent.id || !token(value.model) || value.effort && !token(value.effort) ||
      !resolve(agent, value)) continue
    const cards = item.cards.filter(key => /^[a-zA-Z0-9_-]{1,100}$/.test(key))
    if (cards.length) hints.push([cards.join('/'), value.model, value.effort].filter(Boolean).join(' '))
  }
  return hints.length ? '\n\n要派人时用的模型和强度：' + hints.join('，') + '。不为换模型多派人。' : ''
}

// An engine from 15.24.6 on tells every role itself how to look up its Skills. An older one gets
// one line with the bundled reader, which prints its own rules with the list.
async function skillNote(project, cards, bundled) {
  if (!cards.length) return ''
  const reader = 'workflow/engine/tools/role_skills.py'
  const installed = join(project.path, reader)
  if (project.managed) return '\n\n岗位 Skills：接单和派人时，通过本次委托编号运行 role_skills.py 卡名，查这张卡的清单。'
  if (!bundled && await regular(installed).catch(() => false) &&
    (await readFile(installed, 'utf8')).includes('\nDEFAULTS = ')) return ''
  return "\n\n岗位 Skills：接单和派人时，用 python3 -IB '" + join(source, 'template', reader).replaceAll("'", "'\\''") +
    "' --here 卡名 查这张卡的清单。"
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

export function desk(orca, execute = run, { list = installed, open = openChat, catalogue = catalog, look = chatState, topic = chatTopic, show = showChat, file = openFile,
  readUpgrade = upgradeReply, later = work => setTimeout(work, 4500).unref?.(),
  flowLater, readWork = upgradeReply,
  home = source, page = openPage, origin = async () => ({ kind: 'unknown', channel: 'stable' }), prepareOnOpen = false,
  recoverWork = prepareOnOpen } = {}) {
  // Orca refuses a whole value over one undefined field in it. Those are left out here, for every caller.
  const { host, storage: store } = orca
  orca = { host, storage: { get: key => store.get(key), delete: key => store.delete(key),
    set: (key, value) => store.set(key, JSON.parse(JSON.stringify(value))) } }
  const personal = notebook(orca.storage)
  const runtime = runtimes({ home, exec: command, origin })
  const candidate = (row, approved) => inspect(row, runtime, approved)
  let agy // Asking Antigravity takes several seconds. Once per worker is enough.
  // undefined only when this worker starts. null means there is none to work from until the board is
  // read again. A failed read leaves the last one in place: every step checks its row in Lark anyway.
  let snapshot
  let reading // The board read under way. It holds nothing up. A newer read or a write ends it, as its answer would be out of date.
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
  /** `pin` names the role a saved choice belongs to. Refreshing cannot bring that one back, so `fix` says what can. */
  function enabled(input, agents, pin, fix = '请刷新后重选。') {
    const agent = agents.find(a => a.id === input.agent)
    check(agent, (pin ? pin + '固定的' : '这个') + '会话工具没在 Orca 启用，' + fix)
    const picked = resolve(agent, input)
    check(picked, (pin ? pin + '固定的模型或强度已经没有了，' : '这个模型或强度现在选不了，') + fix)
    return { agent, ...picked }
  }
  async function plan(project, card, input = {}, signal) {
    // A personal edit does not change the workspace fingerprint. Re-read the local rows
    // just before starting, including for duty and main's migration dialog.
    const [{ agents, session }, { items = [], skillCards = [], bundledReader, disabled = [], roleIssue }] = await Promise.all([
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
    const own = input.once !== true && role?.mine && role.label
    const pick = enabled(input.once === true || input.agent ? input : pinned || session, agents, own || undefined,
      own ? (input.action ? '点「更换」，或' : '') + '去「岗位管理」恢复预设。' : undefined)
    // A manual model choice identifies the pin to verify, not who will receive the task.
    const taskCard = input.action === 'chat' ? input.taskCard ?? card : card
    const text = input.action === 'chat' && typeof input.form?.text === 'string'
      ? input.form.text.trim().replace(/^[/$]hive\s+/i, '') : ''
    // A model pin can differ from the recipient. Recheck the requested
    // card even for a one-off model or a project role without a preset.
    const named = text.match(/^岗位\s+([a-z][a-z0-9-]*)(?=[，,\s]|$)/)?.[1]
    const target = named && items.find(i => i.kind === 'session' && !i.delegated && i.cards.includes(named))
    const implicit = input.action === 'chat' && !taskCard && !named && !/^[/$]/.test(text) && 'assistant'
    check(!roleIssue, roleIssue)
    check(![card, taskCard, named, implicit].some(key => disabled.includes(key)), '本项目已停用该岗位，请重新选择。')
    if (named) check(target, '请核实项目岗位是否可直接接单。')
    // Only a complete query may skip the lost-receipt record. A memo is a write, even when handled directly.
    const query = text.replace(/[？?。!！]+$/, '').trimEnd()
    const readOnly = ['inspect', 'discuss'].includes(input.action) || input.action === 'chat' && input.conversation === true ||
      /^(?:检查|盘点|查看)项目知识库$/.test(query) ||
      /^(?:查进度|进度|开发完了吗|能否开工|看待办)(?:\s*(?:NO\.\d+|(?:bug\s*)?#?\d+|(?:DB|DY|R)-\d+)|\s+[\w.-]+)?$/i.test(query) ||
      /^(?:查岗位(?:\s+[\w\p{Script=Han}-]+)?|谁负责值班|PR\s*审批人归谁管|查?工作进展|Hive\s*现在在做什么|哪些中断了|交接单)$/iu.test(query)
    const direct = readOnly || /^记一下/.test(text)
    const models = direct || target?.project || taskCard === 'setup' ? '' : delegation(items, pick.agent, taskCard)
    const skills = direct ? '' : await skillNote(project, skillCards, bundledReader)
    return { ...pick, note: models + skills, readOnly, disabled }
  }
  async function workspaces() {
    const { workspaces, truncated } = await orca.host.call('workspace.list', {})
    const usable = workspaces.filter(w => !w.hostId || w.hostId === 'local')
    return { usable, truncated }
  }
  // Where a recorded session lives, and how to show it again.
  const visit = {
    // By its path, or by what Orca answers for a chat: <repository>::<path>, or the id of a folder workspace.
    find: async home => {
      const real = path => realpath(path).catch(() => path)
      const target = await real(home.replace(/^[^/]*::/, ''))
      const { usable } = await workspaces()
      const paths = await Promise.all(usable.map(w => real(w.path)))
      const found = usable.find(w => w.id === home) || usable[paths.indexOf(target)]
      return found && { id: found.id, name: short(found.name || found.project || target.split('/').at(-1)) }
    },
    open: ({ id }) => orca.host.call('workspace.open', { workspaceId: id }),
    show,
    // Orca refuses a terminal that is gone.
    focus: terminalId => orca.host.call('terminal.focus', { terminalId }).then(() => true, () => false),
    resume: async ({ id }, agent, sessionId) =>
      (await orca.host.call('agent.resume', { workspaceId: id, agent, sessionId }).catch(() => null))?.terminalId
  }
  async function lookup(id, approved) {
    const { usable } = await workspaces()
    const found = usable.find(w => w.id === id)
    if (!found) {
      const { branch } = (await saved()).find(p => p.id === id) || {}
      throw Object.assign(new Error((branch ? branch + ' ' : '') + '这个工作区不在 Orca 里了。'), { recheck: true })
    }
    const project = await candidate(found, approved).catch(() => null)
    check(project, stale)
    return project
  }
  async function current(id, key) {
    const project = await lookup(id)
    check(project.key === key, stale)
    return project
  }

  // Chats opened here that no work record covers, so that the person can find them again. Kept in this plugin only.
  const fresh = item => Date.now() - item.at < 7 * 86400000
  const recents = async repo => ((await orca.storage.get(recentKey))?.[repo] || []).filter(fresh)
  // Each of these reads the list and writes it back. One at a time, or the later one drops what the earlier one kept.
  let listing = Promise.resolve()
  const changeRecents = (repo, change) => listing = listing.catch(() => {}).then(async () => {
    const all = await orca.storage.get(recentKey) || {}
    await orca.storage.set(recentKey, { ...all, [repo]: change(all[repo] || []) })
  })
  /** A chat opened with nothing said yet goes by the first thing the person then says in it.
   * Only for those on the page. One closed without a word would be read again at every refresh. */
  async function titled({ repo }, shown) {
    if (!shown.some(item => item.blank)) return shown
    const chats = new Map((await recents(repo)).map(item => [item.id, item.chat]))
    const names = new Map()
    await Promise.all(shown.filter(item => item.blank && chats.get(item.id)).map(async ({ id }) => {
      const text = await topic(chats.get(id)).catch(() => '')
      if (text) names.set(id, text)
    }))
    if (!names.size) return shown
    const name = list => list.map(item => {
      if (!names.has(item.id)) return item
      const { blank, ...rest } = item
      return { ...rest, title: names.get(item.id) }
    })
    await changeRecents(repo, name)
    return name(shown)
  }
  async function noteChat({ repo, path }, entry) {
    const id = 'chat:' + randomUUID()
    await changeRecents(repo, list => [{ id, at: Date.now(), home: path, ...entry }, ...list.filter(fresh)].slice(0, 8))
    return id
  }

  // The UI only sees opaque recent-entry keys. A link is navigation, never a session ID or execution receipt.
  const linkDiscussion = ({ repo, path }, id, workId) => changeRecents(repo, list => list.map(r =>
    r.id === id && r.home === path && r.kind === '讨论' && !r.job && !r.unsure ? { ...r, currentWork: workId } : r))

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
    return async words => {
      const { chat, terminal } = await start(project, agent, entry(agent.id, words + note + context), model, effort, ...quiet)
      return { agent: agent.name, chat, terminal }
    }
  }
  // A shift opens behind whatever the person is doing.
  const duty = shifts({ storage: orca.storage, current, execute, look, launch: async project => {
    await flows.permitsStart(project)
    return usual(project, 'assistant', false)
  },
    back: (project, item) => goBack({ ...item, home: project.path, title: '自动值班' }, { look, visit }) })

  async function goal(input, signal) {
    try {
      const { op, id, key, goalId, revision, turn, text, criteria, note, question, materials, minutes, below, confirm } = input
      const read = ['goal', 'goal-show', 'goal-plan'].includes(op)
      check(read || ['goal-start', 'goal-answer', 'goal-note', 'goal-pause', 'goal-close', 'goal-resume', 'goal-run'].includes(op) && confirm === true)
      const project = await current(id, key)
      check(project.repo.startsWith('git:') && !signal?.aborted, stale)
      if (['goal-start', 'goal-run', 'goal-resume'].includes(op)) await flows.permitsStart(project)
      const result = await execute(project, { op, goalId, revision, turn, text, criteria, note, question, materials, minutes, below, confirm }, read ? signal : undefined)
      return { ok: true, ...result }
    } catch (error) { return refusal(error) }
  }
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
    if (input.op === 'sync-go') await assistance.checkFree(selected)
    return sync(input, selected)
  }

  // Upgrades belong to the saved branch, even when a different project's board is open.
  // A workspace returned by discovery alone is never permission to replace its engine.
  const sameBranch = (p, q) => ['id', 'repo', 'path', 'branch'].every(k => p[k] === q[k])
  async function binding({ id, key, version }) {
    const p = await current(id, key)
    check((await saved()).some(record => record.key === key && sameBranch(p, record)), '项目绑定已变化，请重新检查。')
    check(!p.managed, '共享引擎随插件更新，无需写入仓库。')
    check(p.repo.startsWith('git:') && p.branch && !p.taskCopy && !/^hive\/(task|check)-/.test(p.branch) &&
      !process.env.WF_TASK && !process.env.WF_NIGHT, '请选择日常开发分支。')
    check(p.version === version, '项目版本已变化，请重新检查。')
    return p
  }
  // Run once, in the same serialized request that installed and rebound the engine.
  // Failure here must never make a successful installation look like it needs repeating.
  async function checkInstalled(project, installation, autoAdapt, reviewed) {
    const { id, key, version } = project
    let inspection, job
    try {
      const checked = await upgrade({ id, key, from: version, version, op: 'adapt-preview' },
        undefined, undefined, installation.stamp)
      inspection = afterUpgrade(installation.impact, checked.impact, reviewed)
      if (inspection.state === 'needed' && autoAdapt()) {
        await assistance.checkFree(project)
        job = await startAdaptation(project, { ...checked, delegate: true })
        inspection = job.running ? { ...inspection, state: 'assigned', text: '升级后已自动检查并交给助理。' } :
          { ...inspection, state: 'incomplete', text: '升级已生效，助理未能启动。请核对委托记录。' }
      }
    } catch (error) {
      inspection = { state: 'incomplete', text: '升级已生效，适配检查或交办未完成。' + String(error.message).slice(0, 180) + ' 可用「检查适配」补查。' }
    }
    try {
      await sync.inspected(project, installation.stamp, inspection)
    } catch {
      inspection = { ...inspection, text: inspection.text + ' 检查记录未能保存。' }
    }
    return { inspection, ...(job && { job }) }
  }
  async function upgrade(input, signal, reviewed, after) {
    const { id, key, op } = input
    const applying = op === 'upgrade-apply' || op === 'adapt-apply'
    if (applying) check(input.confirm === true && /^[a-f0-9]{64}$/.test(input.stamp))
    if (op === 'adapt-apply' && !reviewed) check(input.delegate === true, '请先核对检查结果再交给助理适配。')
    const bound = async () => {
      check(!signal?.aborted, '操作已取消，请重新检查。')
      return binding({ id, key, version: input.from })
    }
    const project = await bound()
    if (op === 'upgrade-details') {
      const details = await sync.receipt(project)
      check(details, '改动已提交或又有变化，请重新检查。')
      return details
    }
    if (applying && !reviewed) await assistance.checkFree(project)
    const active = await orca.storage.get(scopeKey) === key
    if (applying && active && (op === 'upgrade-apply' || reviewed)) reading?.stop.abort()
    const result = await sync.upgrade(project, input, bound, reviewed, after)
    if (!applying) return result
    if (result.delegate) {
      check(input.delegate === true && !signal?.aborted, '这次升级需要助理与 TPR 处理，请核对后交办。')
      return { job: await startAdaptation(project, result) }
    }
    if (active) snapshot = null
    // A document-only handoff does not install anything or refresh a saved binding.
    if (result.audit) return { ...result, project }
    let fresh
    try {
      fresh = await lookup(id)
      check(sameBranch(fresh, project) && !fresh.managed && fresh.version === result.version &&
        fresh.configDigest === project.configDigest, stale)
      const records = [...await saved()]
      const index = records.findIndex(p => p.key === key && sameBranch(p, project))
      check(index >= 0, stale)
      records[index] = recordOf(fresh)
      await orca.storage.set(savedKey, records)
      if (active) await orca.storage.set(scopeKey, fresh.key)
    } catch {
      throw Object.assign(new Error('升级文件已写入，未能刷新绑定。请在「管理项目」核对工作区。'), { recheck: active })
    }
    const follow = await checkInstalled(fresh, result, () => input.autoAdapt === true && !signal?.aborted, reviewed)
    return { ...result, project: fresh, ...follow }
  }

  // Only jobs explicitly confirmed on this machine can advance. Status reads never submit work.
  let scheduled = false, advancing = false
  function schedule() {
    if (scheduled) return
    scheduled = true
    later(async () => {
      while (busy) await busy
      scheduled = false
      advancing = true
      const turn = busy = assistance.poll().catch(() => schedule())
      await turn
      advancing = false
      busy = undefined
    })
  }
  const assistance = adaptations({ storage: orca.storage, home, binding, schedule, read: readUpgrade,
    paused: project => flows.paused(project),
    notify: (project, row, freshKey) => flows.syncRecord(project, row.id, freshKey),
    preview: (project, args) => upgrade({ ...args, op: args.audit ? 'adapt-preview' : 'upgrade-preview' }, undefined, undefined, args.after),
    apply: (project, args, reviewed) => upgrade({ ...args, op: args.audit ? 'adapt-apply' : 'upgrade-apply', confirm: true }, undefined, reviewed, args.after),
    launch: async (project, role, text, documents) => {
      const { agent, model, effort, disabled } = await plan(project, role)
      check(!(role === 'assistant' && documents && disabled.includes('documents')), '文档管理员已停用，请先核对项目岗位。')
      check(!disabled.includes('reviewer') && !disabled.includes('tpr'), '审核岗位已停用，不能跳过独立复核。')
      await binding(project)
      // This is an independent upgrade review, never a PR approval or a terminal fallback.
      const result = await open(project.path, agent.id, text, model, effort, false)
      return typeof result === 'string' ? result : result?.chat
    },
    visit: job => goBack({ chat: job.chat, home: job.project.path, title: job.audit ? '文档适配' : '引擎升级' }, { look, visit }) })
  const flows = workflows({ storage: orca.storage, execute, current, saved, home, later: flowLater, read: readWork, look, openFile: file,
    show: async chat => {
      // Revealing a background Work chat alone doesn't select its tab.
      const home = await show(chat)
      const place = home && await visit.find(home)
      if (!place) return false
      await visit.open(place)
      return await show(chat, home) || { moved: place.name }
    },
    upgradeRow: async p => {
      const [job] = await assistance.rows([p])
      return job && workRow(job)
    },
    prepare: async (project, role, first) => {
      const { agent, model, effort, note } = await plan(project, role, { action: 'chat', taskCard: role, ...first })
      const context = await runtime.session(project)
      return async words => {
        const result = await open(project.path, agent.id, entry(agent.id, words + note + context), model, effort, false)
        if (result === false) return false
        return { chat: typeof result === 'string' ? result : result?.chat, model: [agent.id, model, effort].filter(Boolean).join(' · ') }
      }
    } })
  async function startAdaptation(project, result) {
    await flows.permitsStart(project)
    const job = await assistance.start(project, result)
    const row = workRow(job)
    // An upgrade may already be in flight. Failure to link it must not offer a
    // second submission or obscure the original recovery controls.
    try { return { ...job, workId: (await flows.track(project, row.id, row.title)).item.id } }
    catch { return { ...job, text: job.text + ' · 未关联 Work，请从原升级记录跟进，勿重派。' } }
  }
  if (prepareOnOpen) schedule()
  if (recoverWork) flows.restart().catch(() => {}) // A failed registry read cannot grant permission to launch.
  async function workPolicy(project, work) {
    // A pinned runtime may predate W-… . Keep its legacy records and add only the local Work rows.
    if (project.managed && work && project.repo.startsWith('git:') &&
        (work.rows.some(r => r.id.startsWith('night:') && !r.receipts) ||
         await regular(join(dirname(project.repo.slice(4)) + '.wt', '.state', 'work.sqlite3')).catch(() => false))) {
      const { work: bundle } = await execute(project, { op: 'flow-rows' })
      const active = bundle.rows.filter(r => r.flow && !r.closed)
      const kept = work.rows.filter(row => !active.some(w => w.sourceId === row.id && row.summary === 'Work ' + w.id))
      work.total -= work.rows.length - kept.length
      work.rows = kept
      for (const row of kept.filter(r => r.id.startsWith('night:'))) {
        row.receipts = bundle.rows.find(r => r.id === row.id)?.receipts || []
      }
      const extra = bundle.rows.filter(r => r.flow && !work.rows.some(old => old.id === r.id))
      work.rows.unshift(...extra)
      work.total += extra.length
      if (bundle.flowCommand) work.flowCommand = bundle.flowCommand
      if (bundle.unavailable) work.warnings.push(...bundle.warnings)
    }
    return flows.decorate(project, work)
  }

  async function showUpgrade(project, work) {
    if (!work?.rows) return
    const [job] = await assistance.rows([project])
    if (!job || job.state === 'cancelled' || (job.closed && Date.now() - Date.parse(job.updated) > 7 * 86400000)) return
    work.rows = [workRow(job), ...work.rows]
    if (typeof work.total === 'number') work.total++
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

  async function readBoard({ id, key, choose, scope, quiet, full }, signal) {
    const project = await current(id, key)
    check(choose === true || await orca.storage.get(scopeKey) === key, stale)
    const data = await execute(project, { op: 'board', ...(full === true && { full }) }, signal)
    data.notebook = await personal.list(project)
    data.flowPolicy = await workPolicy(project, data.work)
    await showUpgrade(project, data.work)
    data.recent = await titled(project, await presence(data.work, await recents(project.repo), look))
    await current(id, key)
    check(!signal?.aborted)
    // The page has records and Lark could not be read this time. Leave them there.
    if (!data.scope && scope || quiet && data.tables?.length < snapshot?.tables) throw new Error(data.warnings?.[0] || missing)
    // Keep large text in the worker. Only the selected row crosses the frame boundary.
    const rows = new Map(data.rows.map(row => [row.key, row]))
    // A busy project has a thousand rows, so the panel fills in what is empty.
    const board = { ...data, rows: data.rows.map(({ fields, rid, table, ...row }) =>
      Object.fromEntries(Object.entries(row).filter(([, value]) => value !== false && value?.length !== 0))) }
    // Completed originals have no actions or intents. Keep them out of the writable snapshot.
    if (board.history) {
      const live = new Map(board.rows.map(item => [item.key, item]))
      for (const item of board.history) {
        if (live.has(item.key)) live.get(item.key).history = true
        else board.rows.push({ ...item, groups: { results: '原单' } })
      }
      delete board.history
    }
    check(rows.size === data.rows.length, '项目清单里有重复的记录，请刷新。')
    if (choose) await remember(project)
    const tasks = data.work?.rows?.filter(row => row.about).map(row => [row.id, row.about]) || []
    snapshot = { project, rows, scope: data.scope, local: data.local || [], tables: data.tables?.length, sent: new Set(),
      bugOwner: data.bugOwner,
      titles: { ...Object.fromEntries(tasks), ...Object.fromEntries(Object.entries(data.originals || {}).map(([id, row]) => [id, row.title])) },
      observed: data.scope ? { scope: true, complete: data.missing?.length === 0 } : null }
    return board
  }
  /** What the asked rows say, as many as one reply carries. Null for one that is not on the list. */
  function contents(keys) {
    const open = {}
    let size = 0
    for (const key of Array.isArray(keys) ? keys : []) {
      const fields = snapshot?.rows.get(key)?.fields || null
      size += Buffer.byteLength(JSON.stringify(fields))
      if (size > 300000 && Object.keys(open).length) break
      open[key] = fields
    }
    return open
  }
  async function board(input, signal) {
    if (input.choose === true) reading?.stop.abort()
    const { path } = await current(input.id, input.key)
    const [read, tools] = await Promise.all([readBoard(input, signal), choices(path)])
    // The rows open on screen, so they can be drawn again in one go.
    const reply = { ...read, ...tools, sessionCards, open: contents(input.open),
      config: await compare(path, read.config, [], tools) }
    // Orca carries less than 1 MB. A busy project's list is over that, and packed it is a tenth of its size.
    if (Buffer.byteLength(JSON.stringify(reply)) >= 950000) reply.rows = gzipSync(JSON.stringify(reply.rows)).toString('base64')
    return reply
  }
  async function reread(input, signal) {
    while (busy) await busy
    reading?.stop.abort()
    let done
    const own = reading = { stop: new AbortController(), done: new Promise(resolve => { done = resolve }) }
    try {
      return { ok: true, ...await board(input, AbortSignal.any([own.stop.signal, signal].filter(Boolean))) }
    } catch (error) {
      return { ...refusal(error), superseded: own.stop.signal.aborted }
    } finally {
      if (reading === own) reading = undefined
      done()
    }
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
      const lapsed = !last && (await saved()).find(p => p.key === selected)?.key
      // 0.2 stored just the last fingerprint. Migrate only an exact match.
      if (last && !(await saved()).some(p => p.key === selected)) await remember(last)
      const { version: pluginVersion } = JSON.parse(await readFile(manifest, 'utf8'))
      if (opening && (await opening).error) issues.push((await opening).error)
      const { version, held } = await sync.carried().catch(() => ({ version: '', held: '未能核对插件内置引擎，请重新检查。' }))
      const bindings = await saved()
      const targets = input.updates === true ? projects.filter(p => !p.managed &&
        bindings.some(record => p.key === record.key && p.repo === record.repo)) : []
      const receipts = targets.length ? await sync.receipts(targets) : {}
      const inspections = targets.length ? await sync.inspections(targets) : {}
      return { projects, installable, truncated, pluginVersion, saved: bindings, selected: last?.key || null,
        engine: { version, held, receipts, inspections, jobs: await assistance.rows(bindings) }, issues, ...(lapsed && { lapsed }) }
    }
    if (['upgrade-preview', 'upgrade-apply', 'upgrade-details', 'adapt-preview', 'adapt-apply'].includes(op)) return upgrade(input, signal)
    if (op === 'upgrade-status') return { jobs: await assistance.rows(await saved()) }
    if (['upgrade-report', 'upgrade-stop', 'upgrade-back', 'upgrade-answer', 'upgrade-resume'].includes(op)) {
      const record = (await saved()).find(item => item.id === id)
      check(record && !signal?.aborted, '请先在管理项目中核对原绑定。')
      if (['upgrade-answer', 'upgrade-resume'].includes(op)) await flows.permitsStart(record)
      return assistance.handle(input, record)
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
      await assistance.checkFree(records.find(p => p.key === key))
      await flows.forget(records.find(p => p.key === key))
      const remaining = records.filter(p => p.key !== key)
      await orca.storage.set(savedKey, remaining)
      if (await orca.storage.get(scopeKey) === key) {
        snapshot = null
        await orca.storage.delete(scopeKey)
      }
      return { saved: remaining }
    }
    if (op === 'board') return board(input, signal)
    if (op === 'note-save' || op === 'note-read') {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key && !signal?.aborted, stale)
      return personal.handle(project, input)
    }
    if (op.startsWith('flow-')) {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key && !signal?.aborted, stale)
      let source
      if (op === 'flow-create' && input.row || op === 'flow-action' && input.action === 'refresh-source') {
        const row = snapshot?.rows.get(input.row)
        check(snapshot?.project.key === key && snapshot.scope && input.scope === snapshot.scope &&
          row?.intents?.includes('handle') && !snapshot.sent.has(row.key) && input.version === row.fingerprint, stale)
        const mode = input.mode || 'follow'
        check(mode === 'follow' || row.handling === mode && ['work', 'review', 'open'].includes(mode), stale)
        source = { action: 'handle', scope: snapshot.scope, row: row.key, source: row.table, version: row.fingerprint, mode }
      }
      let note
      if (op === 'flow-create' && input.noteId != null) {
        check(!source && !input.row && input.confirm === true)
        note = await personal.snapshot(project, input.noteId, input.version)
      }
      const result = await flows.handle(project, input, source, note)
      if (op === 'flow-create' && typeof input.discussion === 'string' && result.item?.id) {
        // Failing to update an optional shortcut must never cause a second handoff.
        await linkDiscussion(project, input.discussion, result.item.id).catch(() => {})
      }
      if (['flow-policy', 'flow-pause'].includes(op) && !result.policy.paused) schedule()
      return result
    }
    if (['work', 'work-detail', 'work-reclaim', 'work-open'].includes(op)) {
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key && !signal?.aborted, stale)
      const reply = await workView(input, {
        execute: (args, token) => execute(project, args, token), look, visit, signal, recents: await recents(project.repo),
        verify: async () => {
          await current(id, key)
          check(await orca.storage.get(scopeKey) === key, stale)
        }
      })
      if (op === 'work') {
        reply.recent = await titled(project, reply.recent)
        reply.notebook = await personal.list(project)
        reply.flowPolicy = await workPolicy(project, reply.work)
        await showUpgrade(project, reply.work)
      }
      if (op === 'work-reclaim') await flows.syncRecord(project, input.workId).catch(() => {})
      return reply
    }
    if (op === 'work-answer' || op === 'work-drop') {
      const { name, ask, text } = input
      check(input.confirm === true && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(name) && !signal?.aborted)
      if (op === 'work-answer') check(typeof text === 'string' && text.trim() && text.length <= 2000, '写一句你的决定。')
      const project = await current(id, key)
      check(await orca.storage.get(scopeKey) === key, stale)
      if (op === 'work-answer') await flows.permitsStart(project)
      const reply = await execute(project, { op, name, ask, text })
      await flows.syncRecord(project, 'dev:' + name).catch(() => {})
      return reply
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
      check(!signal?.aborted && (writing ? confirm === true : ['check', 'show', 'open'].includes(action)))
      if (action === 'open') {
        // The engine picks the file from its own listing, with the checks it makes before showing one.
        const { document } = await execute(project, { op, action: 'show', topic }, signal)
        check(!/^https:/i.test(document.source) && /\.html?$/i.test(document.source), '这份不是网页，请重新检查知识库。')
        await current(id, key)
        const { ok } = await page(join(project.path, document.source))
        check(ok, '没能打开浏览器。请在项目里打开 ' + document.source + '。')
        return {}
      }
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
    // re-read a previously selected workspace. The panel's original scope must still
    // match, and a write also says what the person saw, so an open form cannot act on news.
    // A record written here a moment ago goes by how it reads after that.
    if (reading && (snapshot === undefined || op === 'write' && snapshot?.sent.has(input.row))) await reading.done
    if (snapshot === undefined) {
      snapshot = null // One try for all rows waiting here.
      await readBoard({ id, key, scope: input.scope }, signal)
    }
    check(snapshot && snapshot.project.key === key && snapshot.scope === input.scope)
    const row = input.row && snapshot.rows.get(input.row)
    if (op === 'detail') {
      if (input.rows) return { open: contents(input.rows) }
      check(row, '这条不在工作台上了，可能刚办完或被挪走。')
      return { fields: row.fields }
    }
    const project = await current(snapshot.project.id, key)
    check(!signal?.aborted)
    const action = input.action
    const request = { op, scope: snapshot.scope, row: row?.key, source: row?.table, action, form: input.form || {} }
    const offered = op === 'write' ? row?.actions : row?.intents
    if (input.row && !offered?.includes(action)) {
      throw Object.assign(new Error((row?.ref || '这条') + ' 刚有变化，现在不能这样办了。'), { changed: true })
    }
    if (op === 'write') {
      check(snapshot.scope && (row || ['todo', 'idea', 'bug', 'question', 'need', 'research'].includes(action)))
      // A project pinned to an older shared bridge would silently discard the selected owner.
      if (action === 'bug') check(snapshot.bugOwner, '当前共享引擎不支持指定 Bug 负责人。这次没写，请更新引擎或在飞书原表登记。')
      const { sent } = snapshot
      if (sent.has(row?.key)) throw Object.assign(new Error((row.ref || '这条') + ' 刚写过，还没读到结果，这次没写。'), { unsure: true })
      reading?.stop.abort()
      // Nobody writes to it again before it has been read again, unless it is certain that nothing was written.
      if (row) sent.add(row.key)
      const seen = input.seen && typeof input.seen === 'object' ? input.seen : {}
      return execute(project, { ...request, seen }).catch(error => {
        if (!error.unsure) sent.delete(row?.key)
        throw error
      })
    }
    if (input.row) check(row)
    else if (action === 'handle' || action === 'discuss') {
      const { task } = request.form
      check(task && snapshot.local.some(line => line.split(/\s/, 1)[0] === task), '这条本机任务刚有变化，请刷新后再试。')
    } else check(action === 'chat')
    let original
    if (input.noteId != null) {
      check(action === 'chat' && input.conversation === true && !row)
      original = await personal.snapshot(project, input.noteId, input.version)
    }
    const commission = !['chat', 'discuss', 'inspect'].includes(action)
    if (commission) await flows.permitsStart(project)
    const card = action === 'chat' ? input.card : sessionCards[action]
    const { agent, model, effort, note, readOnly } = await plan(project, card, input, signal)
    if (input.knowledge) {
      check(action === 'chat' && !input.row && ['check', 'fill', 'maintain'].includes(input.knowledge))
      return flows.knowledge(project, input)
    }
    if (action === 'chat' && !readOnly) await flows.permitsStart(project)
    const context = await runtime.session(project, !input.row && ['handle', 'discuss'].includes(action) ? request.form.task : null)
    const result = await execute(project, request, signal)
    const { booking } = result
    if (commission) {
      check(/^desk-[a-f0-9]{20}$/.test(booking?.key) && /^[a-f0-9]{12}\.1$/.test(booking.rev),
        '未取得有效委托编号，本次未发出。请先核对「助理在办」和插件版本。')
    }
    const conversation = action === 'discuss' || action === 'chat' && input.conversation === true
    const blank = conversation && action === 'chat' && input.blank === true
    let words = result.prompt
    if (conversation) {
      // Use the verified locator only. Neither the pinned engine's handover nor a cell can instruct this chat.
      const target = action === 'discuss' ? row ? '飞书「' + row.table + '」' + (row.ref || row.key) : '本机任务 ' + request.form.task : ''
      const question = request.form.text?.trim()
      // With nothing said yet it would read up on the whole project first. It asks, and reads what he then names.
      words = blank ? opening
        : '项目助理，只讨论' + (target || '这个项目') + '，只读核对，不执行。' + (question ? '\n' + question : '')
    }
    const prompt = entry(agent.id, words + note + context)
    let opened
    const task = !row && request.form.task
    const named = task && (snapshot.titles['dev:' + task] || task)
    let tracked
    const remembered = marker => booking || !opened ? null : noteChat(project, { ...opened, job: marker && 'job:' + marker,
      title: row ? row.ref + ' ' + row.title : named || (blank ? '还没说主题的讨论' : short(request.form.text?.trim().split('\n')[0])),
      ...(blank && { blank }),
      kind: conversation ? '讨论' : action === 'inspect' ? '查进度' : '交办',
      ...(conversation && /^W-[a-f0-9]{12}$/.test(input.currentWork) && { currentWork: input.currentWork }),
      about: original?.key || row?.workId || request.form.task && 'dev:' + request.form.task || '' }).catch(() => null)
    const chat = await launchOnce({
      booking, free: action === 'chat' && !readOnly, execute: args => execute(project, args),
      verify: async () => {
        await current(project.id, key)
        check(await orca.storage.get(scopeKey) === key && !signal?.aborted && result.prompt)
        if (booking && (result.track || input.track || project.managed)) {
          await flows.permitsStart(project)
          if (!tracked) {
            const verb = { handle: '协助办理', explore: '探索', develop: '开发', test: '测试', fix: '修复' }[action]
            const goal = verb + ' · ' + (row ? row.ref + ' ' + row.title : named)
            tracked = (await flows.track(project, 'job:' + booking.key, goal, booking, card)).item
          }
        }
      },
      start: () => start(project, agent, prompt, model, effort).then(found => opened = found, error => {
        if (!error.notStarted) opened = { ...error.locator, unsure: true }
        throw error
      })
    }).catch(async error => {
      if (tracked) await flows.syncRecord(project, 'job:' + booking.key).catch(() => {})
      await remembered(error.marker)
      throw error
    })
    const discussion = await remembered()
    if (tracked) return { tracked: true, item: tracked, message: (action === 'handle' ? '已交给助理' : '已按原授权交办') +
      ' · ' + tracked.id + (chat ? '。' : '，已在终端开始。') }
    if (result.project) return { tracked: true, message: '已交助理核对原需求。在「助理在办」看同一份委托的进展和本机候选。' }
    if (action === 'handle') return { tracked: !!booking, message: '已将这条任务交给助理，请在 ' + agent.name + (chat ? ' 会话' : ' 终端') + '查看进展。' }
    // Show the person's own words, never the ones wrapped around them.
    const text = String(input.form?.text || '').trim().replace(/\s+/g, ' ')
    const said = blank ? '直接说想聊什么' : text ? '发出了「' + text.slice(0, 40) + (text.length > 40 ? '…' : '') + '」'
      : row ? ({ develop: '开始开发 ', fix: '开始修 ', test: '开始测 ', explore: '开始探索 ' }[action] || '在说 ') + row.ref
        : '在说「' + named + '」'
    return { tracked: !!booking, ...(conversation && discussion && { discussion }), message: chat ? '已打开 ' + agent.name + ' 对话，' + said + '。'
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
    if (String(input?.op).startsWith('duty')) {
      const reply = await duty(input)
      if (reply.ok && reply.duty && (reply.duty.unified || reply.duty.scope?.length)) {
        try { await flows.dutyChanged(await current(input.id, input.key), reply.duty) }
        catch { reply.duty.intakeIssue = '请核对项目状态后刷新，自动接单尚未连接。' }
      }
      return reply
    }
    if (input?.op === 'goal' || String(input?.op).startsWith('goal-')) return goal(input, signal)
    // Reading again goes on beside whatever the person does next.
    if (input?.op === 'board' && input.choose !== true) return reread(input, signal)
    // Opening a row waits its turn: the first one after an idle spell re-reads
    // the whole board. So does picking another project while this one is read.
    // Everything else is refused, so a write can never queue up.
    while (busy && (advancing || ['board', 'projects', 'detail', 'note-read', 'work-detail', 'flow-detail', 'work', 'sync', 'upgrade-status', 'upgrade-report'].includes(input?.op))) await busy
    // The panel reads these on its own when the person comes back to it, so a click meanwhile must not be refused.
    if (['work', 'work-detail', 'flow-detail'].includes(input?.op)) {
      try { return { ok: true, ...await handle(input, signal) } }
      catch (error) { return refusal(error) }
    }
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
  const answer = desk(orca, run, { origin: installSource, prepareOnOpen: true })
  // Orca takes plain JSON only. One undefined field and the panel gets no answer at all.
  orca.panels.handle('hive.cli', async (...args) => JSON.parse(JSON.stringify(await answer(...args))))
}
