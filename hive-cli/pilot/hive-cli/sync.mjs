// Branch upgrades and the older main sync share the bundled installer, never the target selection.
// Reading status never fetches or writes, even for projects linked by an older plugin.
// What can be checked is checked before anything moves. Work that is not committed is never overwritten.
import { createHash } from 'node:crypto'
import { copyFile, lstat, mkdir, mkdtemp, open as openFile, readFile, readlink, realpath, rename, rm, rmdir, stat, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, normalize } from 'node:path'
import { assess, candidate, digest as fingerprint } from './impact.mjs'

// What is remembered of each project, by its path:
//   files  every content this plugin may have left in it, by file name
//   put    the last version installed, which may have moved to a pull request
//   owed   nobody has been handed the steps of the versions after this one yet
const linkKey = 'linkedProjects'
const upgradesKey = 'branchUpgrades'
const stamp = 'workflow/engine/VERSION' // Written last, so a project stopped halfway still counts as the old version.
const templateFile = name => /^workflow\/engine\/templates\/[^/]+\.md$/.test(name)
const remote = 'refs/remotes/origin/main'
const none = '0'.repeat(40) // What git calls a file that is not there.
const valid = version => /^\d+\.\d+\.\d+$/.test(version)
const places = ['/workflow', '/.claude', '/.agents', '/.gitignore', '/.gitattributes']
// Says that no project has anything to do. It has to be a sentence of its own: "others have no steps" still leaves some.
const calm = /(^|[。；：:]|项目侧|默认)\s*无需?手工步骤|项目侧要你动手\*\*[：:]\s*无([。（\s]|$)/m

/** Why a project was not renewed, in a few words. `tell` says what to do about it, `files` are the ones somebody
 * is working on, and `steps` is what to agree to first. */
class Stop extends Error {
  constructor(why, more) {
    super(why)
    Object.assign(this, more)
  }
}

/** Below zero when version `a` is older than `b`. */
function order(a, b) {
  const [x, y] = [a, b].map(version => String(version).split('.').map(Number))
  return [0, 1, 2].map(i => (x[i] || 0) - (y[i] || 0)).find(Boolean) || 0
}

// Git stores the executable bit separately from the blob. Both belong to the user.
const entry = (hash, mode) => hash === none ? none : hash + ':' + mode
const content = (data, mode) => entry(createHash('sha1').update('blob ' + data.length + '\0').update(data).digest('hex'),
  mode & 0o100 ? '100755' : '100644')

/** The git blob id and mode of a file. A folder, or one reached through a link, is something else and matches nothing. */
async function blob(path) {
  const found = await lstat(path).catch(error => { if (!['ENOENT', 'ENOTDIR'].includes(error.code)) throw error })
  if (!found) return none
  if (!found.isFile() || await realpath(path) !== path) return 'elsewhere'
  return content(await readFile(path), found.mode)
}
async function remove(path) {
  await rm(path, { force: true })
  for (let dir = dirname(path); await rmdir(dir).then(() => true, () => false); dir = dirname(dir)); // Only empty folders go.
}
/** Moves a file into place in one go, so that nobody ever finds half of it. */
async function place(source, target) {
  await mkdir(dirname(target), { recursive: true })
  await rename(source, target).catch(async error => {
    if (error.code !== 'EXDEV') throw error
    const dir = await mkdtemp(join(dirname(target), '.hive-'))
    try {
      await copyFile(source, join(dir, 'new'))
      await rename(join(dir, 'new'), target)
    } finally { await rm(dir, { recursive: true, force: true }) }
  })
}

/** `home` is the folder that holds this plugin's `template/`. `projects(selected)` lists this repo's main workspaces,
 * `moved(old, fresh)` hears that one has new content, `open(project)` shows it and `talk(project, words)` starts a chat there. */
export function syncs({ storage, home, exec, projects, moved, open, talk }) {
  const last = new Map() // Keep an unanswered question or a failed attempt until a retry.
  let turn = Promise.resolve()

  // Hooks of the project are for people's own commits and must not run here.
  const ask = (at, args, more) => exec('git', ['--literal-pathspecs', '--no-optional-locks', '-c', 'core.hooksPath=/dev/null',
    '-c', 'core.fsmonitor=false', ...args], { cwd: at, env: { GIT_TERMINAL_PROMPT: '0', GIT_NO_LAZY_FETCH: '1' }, ...more })
  const words = said => said.trim().slice(-300)
  async function git(at, ...args) {
    const { ok, out, said } = await ask(at, args)
    if (!ok) throw new Stop('git 没做成', { tell: words(said) })
    return out
  }
  const list = out => out.split('\0').filter(Boolean)
  /** What a diff changes: every file with its content before and after. */
  async function diff(at, ...args) {
    const raw = list(await git(at, 'diff', '--raw', '-z', '--no-renames', '--no-abbrev', ...args))
    const files = new Map()
    for (let i = 0; i < raw.length; i += 2) {
      const [oldMode, mode, before, after] = raw[i].slice(1).split(' ')
      files.set(raw[i + 1], [entry(before, oldMode), entry(after, mode)])
    }
    return files
  }
  /** The version of Hive that a commit has. */
  const committed = async (at, commit) => (await ask(at, ['show', commit + ':' + stamp])).out.trim().split(' ')[0]

  const links = async () => await storage.get(linkKey) || {}
  const note = async (path, value) => storage.set(linkKey, { ...await links(), [path]: value })

  /** The Hive this plugin brings, and why it must not go out. A folder being worked on counts once it is on origin/main. */
  async function carried() {
    const version = (await readFile(join(home, 'VERSION'), 'utf8').catch(() => '')).trim()
    if (!valid(version)) return { version: '', held: '这份插件没带 Hive，请照说明从仓库安装。' }
    const working = await stat(join(home, '.git')).then(() => true, () => false)
    const released = !working || !await git(home, 'status', '--porcelain', '--', 'template', 'MIGRATIONS.md', 'VERSION') &&
      (await ask(home, ['merge-base', '--is-ancestor', 'HEAD', 'origin/main'])).ok
    return { version, working, held: released ? '' : '这份插件还在开发，请使用已发布的插件升级项目。' }
  }

  /** What each version after `from` asks people to do by hand, oldest first. See the top of MIGRATIONS.md.
   * `about` is the sentence each one opens with. */
  async function steps(at, from, to) {
    const text = await readFile(join(home, 'MIGRATIONS.md'), 'utf8')
    // The pilot's own steps only reach a project that is in it. Its rules live in the main checkout.
    const main = dirname((await git(at, 'rev-parse', '--path-format=absolute', '--git-common-dir')).trimEnd())
    const pilot = (await Promise.all([at, main].map(dir => stat(join(dir, 'workflow/orca-lark.toml')).catch(() => null)))).some(Boolean)
    return text.split(/^(?=## \d+\.\d+\.\d+\s*$)/m).slice(1).map(part => {
      const [, version, body] = /^## (\S+)([^]*)$/.exec(part)
      return { version, body, text: (/\*\*项目侧要你动手\*\*[^]*/.exec(body)?.[0] || body).trim() }
    }).filter(({ version, body }) => order(from, version) < 0 && order(version, to) <= 0 && !calm.test(body) &&
        (pilot || !/^Orca 试点/.test(body.trim())))
      .reverse().map(({ version, body, text }) => ({ version, text, about: body.trim().split(/[。\n]/)[0].slice(0, 200) }))
  }

  /** Files put in earlier that are still as they were left and not committed. */
  async function waiting(at, files) {
    const names = Object.keys(files)
    if (!names.length) return []
    const dirty = list(await git(at, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--', ...names))
    const kept = await Promise.all(dirty.map(line => line.slice(3))
      .map(async name => {
        const current = await blob(join(at, name))
        // Older plugins recorded only the blob id.
        return (files[name].includes(current) || files[name].includes(current.split(':')[0])) && name
      }))
    return kept.filter(Boolean)
  }
  /** Whether this version has reached origin/main some other way, such as a pull request, and main here is still behind. */
  async function arrived(at, version) {
    const [here, there] = await Promise.all(['HEAD', remote].map(commit => committed(at, commit)))
    return order(here, there) < 0 && order(version, there) <= 0
  }

  async function view(project, link, now) {
    const { id, key, name, path, version } = project
    const row = { id, key, name, path, version }
    try {
      const tried = last.get(path)
      if (tried?.to === now.version && tried.key === key) return { ...row, ...tried, state: tried.steps ? 'ask' : 'blocked' }
      const older = order(version, now.version) < 0
      const files = await waiting(path, link.files)
      const todo = link.owed ? await steps(path, link.owed, version) : []
      if (todo.length) return { ...row, state: 'owed', steps: todo }
      if (!now.held && (older && link.put !== now.version || (older || files.length) && await arrived(path, now.version))) {
        return { ...row, state: 'due' }
      }
      return { ...row, state: files.length ? 'pending' : older && link.put === now.version ? 'aside'
        : order(version, now.version) > 0 ? 'newer' : 'done', files }
    } catch (error) {
      return { ...row, state: 'blocked', why: error.message, tell: error.tell || '' }
    }
  }
  async function overview(rows, now) {
    const { version, held } = now
    if (rows.length !== 1) return { version, projects: [], held: rows.length
      ? '找到多个 main 工作区，无法确定同步目标。请在 Orca 核对工作区。'
      : '请在 Orca 打开当前仓库的 main 工作区，并确认已安装 Hive。' }
    const [project] = rows
    const link = (await links())[project.path] || { files: {} }
    return { version, held: held || (!valid(project.version) ? '无法识别 main 的 Hive 版本，请先检查工作区。' : ''),
      projects: [await view(project, link, now)] }
  }

  /** Stops while an unattended task of this project runs, from whatever folder it was started: engine/wf, ../engine/wf, ./wf. */
  async function idle(at) {
    const wf = ' ' + join(at, 'workflow/engine/wf')
    const { out } = await exec('ps', ['-axwwo', 'command='], { env: { LC_ALL: 'en_US.UTF-8' } }) // Or a path in Chinese comes out escaped.
    if (out.split('\n').map(line => line.split(' _run ')).some(([call, task]) => task && normalize(call).endsWith(wf))) {
      throw new Stop('有自动任务在跑', { tell: '跑完再换，免得它半路换了引擎。' })
    }
  }

  /** Runs the installer on a commit, in a borrowed copy, so nothing in the project moves yet. Returns what it changes. */
  async function build(at, dir, base, now, branch = 'main', manual) {
    await git(at, 'clone', '-q', '--shared', '--no-checkout', '--single-branch', '--no-tags', at, dir)
    await git(dir, 'sparse-checkout', 'set', '--no-cone', ...places)
    const out = await ask(dir, ['checkout', '-q', '--detach', base])
    // A partial or shallow clone may not have all of it yet. Git can leave those files out and still call that done.
    if (!out.ok || await git(dir, 'ls-files', '--deleted')) {
      throw new Stop(branch + ' 的文件没取齐', { tell: '请在对应工作区拉一次代码再试。\n' + words(out.said) })
    }
    // Let the installer see a verified manual upgrade, including files it may need
    // to keep or remove. Never infer a deletion from a file missing at HEAD alone.
    if (manual) for (const [name, [expected]] of Object.entries(manual)) {
      const source = await safePath(at, name), target = await safePath(dir, name)
      if (await blob(source) !== expected || await blob(target) === 'elsewhere') changed(name)
      await mkdir(dirname(target), { recursive: true })
      await copyFile(source, target)
      if (await blob(target) !== expected) changed(name)
    }
    const made = await exec('bash', [join(home, 'template/workflow/engine/install.sh'), dir], { env: { WF_SKIP_TABLE_INIT: '1' }, timeout: 60000 })
    if (!made.ok) throw new Stop('安装脚本没跑成', { tell: words(made.said) })
    // An installed plugin has no git history to name, and must not borrow that of a folder around it.
    if (!now.working) await writeFile(join(dir, stamp), now.version + ' plugin\n')
    await git(dir, 'add', '-A', '--sparse')
    return diff(dir, '--cached', 'HEAD')
  }

  async function checkHead(at, expected, branch = 'main') {
    await checkBranch(at, branch)
    if ((await git(at, 'rev-parse', 'HEAD')).trim() !== expected) throw new Stop(branch + ' 已有新提交，请刷新后重试')
  }

  // Git locks the index during checkout and merge. Take the same worktree-specific lock
  // while placing installer files ourselves, so a checkout cannot switch branches midway.
  async function withIndexLock(at, head, work, branch = 'main') {
    const lock = (await git(at, 'rev-parse', '--path-format=absolute', '--git-path', 'index.lock')).trimEnd()
    const handle = await openFile(lock, 'wx').catch(error => { throw new Stop('git 没做成', { tell: error.message }) })
    try {
      await checkHead(at, head, branch)
      await work()
    } finally {
      await handle.close()
      await rm(lock)
    }
  }

  function changed(name) {
    throw new Stop('同步期间文件已变化', { files: [name], tell: '请先检查改动再重试。' })
  }

  // The recovery record crosses a process boundary. Compare both copies again after
  // saving it: a user can have staged a new edit and put the working file back.
  async function restore(at, head, ours) {
    const index = new Map()
    for (const line of list(await git(at, 'ls-files', '--stage', '-z', '--', ...ours.keys()))) {
      const [mode, hash, stage] = line.split(/[ \t]/)
      const name = line.slice(line.indexOf('\t') + 1)
      if (stage !== '0') changed(name)
      index.set(name, entry(hash, mode))
    }
    const tracked = [], loose = []
    for (const [name, { before, staged, work }] of ours) {
      if ((index.get(name) || none) !== staged || await blob(join(at, name)) !== work) changed(name)
      if (before !== none || staged !== none) tracked.push(name)
      else loose.push(name)
    }
    if (tracked.length) {
      await checkHead(at, head)
      await git(at, 'restore', '--source=' + head, '--staged', '--worktree', '--', ...tracked)
    }
    if (loose.length) await withIndexLock(at, head, async () => {
      if (await git(at, 'ls-files', '--', ...loose)) throw new Stop('暂存区已变化，请刷新后重试')
      for (const name of loose) {
        if (await blob(join(at, name)) !== ours.get(name).work) changed(name)
        await remove(join(at, name))
      }
    })
  }

  async function install(at, dir, made, base, sparse) {
    if (!made.size) return
    await withIndexLock(at, base, async () => {
      for (const name of [...made.keys()].sort((a, b) => (a === stamp) - (b === stamp))) {
        const [before, after] = made.get(name)
        const path = join(at, name)
        const current = await blob(path)
        if (current !== before && !(current === none && sparse.has(name))) changed(name)
        if (after === none) await remove(path)
        else await place(join(dir, name), path)
      }
    })
  }

  /** Moves main up to `base` and, unless that has it already, puts this plugin's version on top. */
  async function replace(at, link, now, { head, base, behind, fresh, keep, recheck }) {
    const dir = await mkdtemp(join(await realpath(tmpdir()), 'hive-sync-'))
    try {
      const made = fresh ? await build(at, dir, base, now) : new Map()
      // Every file that is about to change, as main has it now and as it will be. Those put in earlier go back to main's first.
      const plan = await diff(at, head, base)
      const earlier = keep ? [] : Object.keys(link.files).filter(name => !plan.has(name))
      for (const name of earlier) plan.set(name, [none, none])
      for (const line of earlier.length ? list(await git(at, 'ls-tree', '-r', '-z', 'HEAD', '--', ...earlier)) : []) {
        const [mode, , hash] = line.split(/[ \t]/)
        plan.set(line.slice(line.indexOf('\t') + 1), Array(2).fill(entry(hash, mode)))
      }
      for (const [name, [before, after]] of made) plan.set(name, [plan.has(name) ? plan.get(name)[0] : before, after])

      // Re-list the workspaces before reading local edits. That call can be slow, and
      // the workspace fingerprint does not cover every file the installer writes.
      await recheck()
      await idle(at)
      await checkHead(at, head)
      if (behind && (await ask(at, ['rev-parse', '-q', '--verify', 'MERGE_HEAD'])).ok) {
        throw new Stop('main 有未完成的合并', { tell: '请先处理当前合并再重试。' })
      }
      // What is not as committed, with the content that is staged. That may be the only copy of somebody's work.
      const edited = new Map(list(await git(at, 'status', '--porcelain=v2', '-z', '--no-renames', '--untracked-files=no')).map(line => {
        const parts = line.split(' ')
        return line[0] === 'u' ? [parts.slice(10).join(' '), 'conflict'] : [parts.slice(8).join(' '), entry(parts[7], parts[4])]
      }))
      const sparse = new Set()
      for (const line of list(await git(at, 'ls-files', '-v', '-z'))) { // Git keeps quiet about files it was told to skip.
        const name = line.slice(2), before = plan.get(name)?.[0]
        if (line[0].toUpperCase() === 'S') sparse.add(name)
        if (line[0] !== 'H' && before && !edited.has(name) && ![before, none].includes(await blob(join(at, name)))) edited.set(name, before)
      }
      // A new name can be taken by what main has now: a folder, a link or other capitals. Those make way when it moves up.
      const free = async name => await blob(join(at, name)) === none ||
        !made.has(name) && !await git(at, 'ls-files', '--others', '--', name)
      const ours = new Map(), theirs = []
      for (const [name, [before, after]] of plan) {
        const path = join(at, name)
        if (!edited.has(name) && (before !== none || await free(name))) continue // Still as main has it.
        const known = [before, after, ...link.files[name] || []]
        const staged = edited.get(name) ?? before, work = await blob(path)
        // A legacy blob without a mode is useful for display, never proof of ownership.
        if (!keep && (made.has(name) || link.files[name]) && known.includes(staged) && known.includes(work)) {
          ours.set(name, { before, staged, work })
        } else theirs.push(name)
      }
      if (theirs.length) {
        throw new Stop('有 ' + theirs.length + ' 份没提交的改动挡着', { files: theirs, tell: '下面这些不是插件写的，换了会盖掉。提交、还原或者挪开以后再试。' })
      }

      // Until all of it is in place, what was there and what is coming both count as this plugin's. So a stop halfway can go on.
      const both = { ...link.files }
      for (const [name, [, after]] of made) both[name] = [...new Set([...both[name] || [], after])]
      if (!keep) await note(at, { ...link, files: both, put: '' })
      if (ours.size) await restore(at, head, ours)
      if (behind) {
        await checkHead(at, head)
        // Cutting this short would leave half of it, so it gets time.
        const merged = await ask(at, ['merge', '-q', '--ff-only', '--no-autostash', '--no-overwrite-ignore', base], { timeout: 5 * 60e3 })
        if (!merged.ok) throw new Stop('main 没拉下来', { tell: words(merged.said) })
      }
      if (keep) return
      await install(at, dir, made, base, sparse)
      await note(at, { ...link, files: Object.fromEntries([...made].map(([name, [, after]]) => [name, [after]])), put: now.version })
    } finally {
      await rm(dir, { recursive: true, force: true })
    }
  }

  async function checkBranch(at, branch) {
    if (await lstat(join(at, 'workflow/hive-runtime.toml')).catch(error => {
      if (error.code !== 'ENOENT') throw error
    })) throw new Stop('已接入共享引擎，停止旧版同步。')
    if ((await ask(at, ['symbolic-ref', 'HEAD'])).out.trim() !== 'refs/heads/' + branch) throw new Stop('工作区已经不在 ' + branch + ' 上')
  }

  // A saved development checkout can be upgraded without selecting it, opening main or
  // contacting a remote. Keep its receipts separate from the main sync's merge history.
  const receiptKey = p => JSON.stringify([p.repo, p.path, p.branch])
  // Some branches were upgraded with install.sh before the plugin had receipts.
  // Recognize only exact, versioned bytes and modes from the bundled release index.
  // A VERSION string alone cannot establish ownership of any other file.
  async function manualInstall({ path: at, version }, from) {
    if (!valid(from) || !valid(version) || order(from, version) >= 0) return
    const index = await readFile(join(home, 'pilot/hive-cli/legacy-files.json'), 'utf8').then(JSON.parse, () => null)
    if (!index?.source?.[version]) return
    const files = {}
    const dirty = await git(at, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all',
      '--', 'workflow/engine', '.claude/skills', '.agents/skills')
    for (const line of list(dirty)) {
      const name = line.slice(3)
      const known = index.files[name.replace(/^\.(agents|claude)\/skills\//, 'skills/')]
      if (name !== stamp && !known) continue
      const file = join(at, name)
      const info = await lstat(file).catch(() => null)
      if (!info?.isFile() || info.nlink !== 1 || info.size > 4 * 1024 * 1024 || await realpath(file) !== file) continue
      const data = await readFile(file)
      if (name === stamp) {
        const line = data.toString()
        if (info.mode & 0o111 || !line.startsWith(version + ' ') ||
            !/^(?:[0-9a-f]{7,40}|plugin|\?)\n?$/.test(line.slice(version.length + 1))) continue
      } else {
        const key = (info.mode & 0o111 ? 'x' : '-') + createHash('sha256').update(data).digest('hex')
        if (!known[key]?.includes(version)) continue
      }
      files[name] = [content(data, info.mode)]
    }
    if (files[stamp]) return { from, files, manual: true }
  }

  async function pending(p, history) {
    const record = history?.[receiptKey(p)]
    if (record?.version === p.version) {
      const files = await waiting(p.path, { ...record.files, ...record.documents })
      if (files.length) return { files, from: record.from, ...(record.manual && { manual: true }),
        ...(files.some(name => record.documents?.[name]) && { adapted: true }) }
    } else if (p.repo.startsWith('git:') && valid(p.version)) {
      const prior = await manualInstall(p, await committed(p.path, 'HEAD'))
      if (prior) return { files: Object.keys(prior.files), from: prior.from, manual: true }
    }
  }
  async function receipt(p) {
    const result = await pending(p, await storage.get(upgradesKey))
    if (result) return { ...result, steps: await steps(p.path, result.from, p.version) }
  }
  // Keep the multi-project reply small. Fetch file names and notes only when opened.
  async function receipts(projects) {
    const history = await storage.get(upgradesKey)
    const counts = {}
    await Promise.all(projects.map(async p => {
      const result = await pending(p, history).catch(() => null)
      if (result) counts[p.key] = result.files.length
    }))
    return counts
  }

  // Record the outcome next to the exact installation. Reading it cannot launch a chat.
  async function inspections(projects) {
    const history = await storage.get(upgradesKey) || {}
    const results = {}
    for (const p of projects) {
      const record = history[receiptKey(p)]
      if (record?.version === p.version && record?.inspection?.result && record.inspection.key === p.key) {
        results[p.key] = record.inspection.result
      }
    }
    return results
  }
  async function inspected(project, id, result) {
    const history = await storage.get(upgradesKey) || {}
    const key = receiptKey(project), record = history[key]
    if (!id || record?.inspection?.id !== id || record.version !== project.version) {
      throw new Stop('升级记录已变化，请重新检查适配。')
    }
    await storage.set(upgradesKey, { ...history, [key]: { ...record,
      inspection: { ...record.inspection, key: project.key, result } } })
  }

  async function safePath(at, name) {
    const file = join(at, name)
    for (let dir = dirname(file); dir !== at; dir = dirname(dir)) {
      const info = await lstat(dir).catch(error => { if (error.code !== 'ENOENT') throw error })
      if (info && !info.isDirectory()) throw new Stop('请先核对文件夹或链接 ' + name)
    }
    return file
  }

  // Index entries and working files are independent. Neither a staged edit nor a
  // hidden/untracked file may be replaced, even if Git status would omit it.
  async function checkFiles(at, changes) {
    if (!changes.size) return
    const index = new Map()
    for (const line of list(await git(at, 'ls-files', '--stage', '-z', '--', ...changes.keys()))) {
      const [mode, hash, stage] = line.split(/[ \t]/)
      index.set(line.slice(line.indexOf('\t') + 1), stage === '0' ? entry(hash, mode) : 'conflict')
    }
    const conflicts = []
    for (const [name, { base, before }] of changes) {
      const file = await safePath(at, name)
      if ((index.get(name) || none) !== base || await blob(file) !== before) conflicts.push(name)
    }
    if (conflicts.length) throw new Stop('有 ' + conflicts.length + ' 处本地改动会被覆盖，请先处理后再预览。' + conflicts.slice(0, 3).join('、'))
  }

  // Keep the exact pre-upgrade bytes until all files have been verified. Roll back
  // only our own writes if a concurrent edit or a filesystem error interrupts us.
  async function writeBranch(at, dir, backup, changes, finish) {
    const applied = []
    try {
      for (const [name, { before, after }] of changes) {
        const file = await safePath(at, name)
        if (await blob(file) !== before) changed(name)
        if (before !== none) {
          await mkdir(dirname(join(backup, name)), { recursive: true })
          await copyFile(file, join(backup, name))
          if (await blob(join(backup, name)) !== before || await blob(file) !== before) changed(name)
        }
        if (after === none) await remove(file)
        else await place(changes.get(name).source || join(dir, name), file)
        applied.push(name)
      }
      for (const [name, { after }] of changes) if (await blob(join(at, name)) !== after) changed(name)
      await finish()
    } catch (error) {
      const failed = []
      for (const name of applied.reverse()) {
        try {
          const file = await safePath(at, name)
          const { before, after } = changes.get(name)
          if (await blob(file) !== after) changed(name)
          if (before === none) await remove(file)
          else await place(join(backup, name), file)
        } catch { failed.push(name) }
      }
      if (failed.length) throw new Stop('升级中断，以下文件又有变化，请手动核对。' + failed.slice(0, 3).join('、'))
      throw error
    }
  }

  async function prepareEngine(at, head, branch, now, prior, dir) {
    // A checkout of a committed link could redirect the installer outside its temporary copy.
    const tree = new Map()
    const twins = { '.agents/skills': '../.claude/skills', '.claude/skills': '../.agents/skills' }
    for (const line of list(await git(at, 'ls-tree', '-rz', head, '--', ...places.map(name => name.slice(1))))) {
      const [mode, , hash] = line.split(/[ \t]/)
      const name = line.slice(line.indexOf('\t') + 1)
      if (mode === '120000' && /^(?:workflow(?:$|\/(?:engine|samples|config\.toml)(?:\/|$))|\.(?:claude|agents)(?:$|\/skills(?:\/|$))|\.gitignore$)/.test(name)) {
        // Some checkouts deliberately share one Skills directory between both tools.
        if (!twins[name] || await git(at, 'cat-file', 'blob', hash) !== twins[name] ||
            await readlink(join(at, name)).catch(() => '') !== twins[name]) throw new Stop('安装范围内有链接，请先核对 ' + name)
      }
      tree.set(name, entry(hash, mode))
    }
    const made = await build(at, dir, head, now, branch, prior?.manual && prior.files)
    made.delete('workflow/config.toml') // The checkout may have an untracked config. Always keep it.
    if (!made.has(stamp)) throw new Stop('无法生成新版引擎，请核对插件和仓库版本。')
    // If a second release reverts a still-uncommitted file, put the original back.
    if (prior) for (const name of Object.keys(prior.files)) {
      const base = tree.get(name) || none
      if (!made.has(name)) made.set(name, [base, base])
    }
    const changes = new Map()
    for (const name of [...made.keys()].sort((a, b) => (a === stamp) - (b === stamp) || a.localeCompare(b))) {
      if (!/^(?:workflow\/engine\/|\.agents\/skills\/|\.claude\/skills\/|workflow\/samples\/README\.md$|\.gitignore$)/.test(name) ||
          normalize(name) !== name || name.includes('/../')) throw new Stop('安装范围异常，请核对 ' + name)
      const [base, after] = made.get(name)
      const before = prior?.files[name]?.[0] || base
      if (before === after) continue
      if (await blob(join(dir, name)) !== after) throw new Stop('无法核对安装文件 ' + name)
      changes.set(name, { base, before, after })
    }
    const pending = Object.fromEntries([...made].filter(([, [a, b]]) => a !== b).map(([name, [, after]]) => [name, [after]]))
    return { changes, pending }
  }

  // A review and an installation reference can only come from the worker, never the panel.
  async function upgrade(project, input, verify, reviewed, after) {
    const { path: at, branch, version } = project
    const audit = input.op === 'adapt-preview' || input.op === 'adapt-apply'
    const now = await carried()
    if (now.held) throw new Stop(now.held)
    const target = audit ? version : now.version
    if (input.version !== target || input.from !== version || !valid(version) ||
        (audit ? order(version, now.version) > 0 : order(version, now.version) >= 0)) {
      throw new Stop('引擎版本已变化或无需升级，请重新检查。')
    }
    await checkBranch(at, branch)
    if (input.op !== 'adapt-preview') await idle(at)
    const head = (await ask(at, ['rev-parse', '--verify', 'HEAD'])).out.trim()
    const original = head && await committed(at, head)
    if (!valid(original) && (!audit || !head)) throw new Stop('请先在 ' + branch + ' 提交首次安装的 Hive，再升级。')
    if (order(original, version) > 0) throw new Stop('提交中的引擎版本更高，请先检查本地版本文件。')
    const history = await storage.get(upgradesKey) || {}
    const previous = history[receiptKey(project)]
    const prior = previous?.version === version && previous.head === head ? previous : await manualInstall(project, original)
    if (after && (!audit || prior?.inspection?.id !== after || now.version !== version)) {
      throw new Stop('本次升级的分支、版本或提交已变化，请重新检查适配。')
    }
    const from = audit && valid(original) ? original : prior?.from || version
    const baseline = after ? prior.inspection.from : from
    const todo = await steps(at, audit ? baseline : prior?.reviewedThrough || from, target)
    const root = (!audit || reviewed) && await mkdtemp(join(await realpath(tmpdir()), 'hive-upgrade-'))
    const dir = root && join(root, 'stage')
    try {
      // The same-version path never stages an installation. Only reviewed Markdown can enter changes.
      const { changes, pending } = audit ? { changes: new Map(), pending: prior?.files || {} } :
        await prepareEngine(at, head, branch, now, prior, dir)
      const files = [...changes.keys()]
      const inspect = async () => {
        if (!audit) return assess({ home, path: at, from: version, to: now.version, files, steps: todo, exec, git })
        // A second upgrade before committing must not dispatch work for the first one again.
        const templates = after ? Object.keys(prior.inspection.templates) : list(await git(at, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all',
          '--', 'workflow/engine/templates')).map(line => line.slice(3)).filter(templateFile)
        // Recheck the installed bytes on every review turn, including just before writing documents.
        if (after) for (const name of templates) {
          if (!templateFile(name) || await blob(await safePath(at, name)) !== prior.inspection.templates[name]) {
            throw new Stop('升级后的模板已变化，请核对本地修改后重新检查适配。')
          }
        }
        const report = await assess({ home, path: at, from: baseline, to: version, bundled: now.version,
          files: templates, steps: todo, exec, git, audit: true, after: !!after })
        return { ...report, baseline: after ? baseline : valid(original) ? original : '', engine: await blob(join(at, stamp)) }
      }
      const impact = await inspect()
      const digest = fingerprint([receiptKey(project), project.id, project.key, head, version, now.version, [...changes], todo, impact,
        ...(after ? [after] : [])])
      const before = !audit && impact.checks.some(c => c.when === 'before')
      const preview = { stamp: digest, files, steps: todo, version: target, impact, before,
        ...(audit && { audit: true }), ...(after && { after }) }
      await verify()
      await checkHead(at, head, branch)
      await checkFiles(at, changes)
      if (input.op === 'upgrade-preview' || input.op === 'adapt-preview') return preview
      if (input.op !== (audit ? 'adapt-apply' : 'upgrade-apply') || input.confirm !== true || input.stamp !== digest) {
        throw new Stop(audit ? '适配范围有变化，请重新检查。' : '升级范围有变化，请重新预览。')
      }
      if (audit && !impact.needs) throw new Stop('没有需要交办的资料。')
      // Older clients requested a combined review. Never infer consent to a separate
      // post-install job or skip an explicit prerequisite on their behalf.
      if (impact.needs && !reviewed && (audit || before || typeof input.autoAdapt !== 'boolean')) {
        return { ...preview, delegate: true }
      }
      const documents = {}
      if (prior?.documents) {
        for (const name of await waiting(at, prior.documents)) documents[name] = prior.documents[name]
      }
      if (reviewed) {
        if (!impact.needs || reviewed.stamp !== digest) throw new Stop('适配范围已变化，请重新预览。')
        const { results, proof } = await candidate(at, impact, reviewed.plan, reviewed.edits)
        if (proof !== reviewed.proof) throw new Stop('候选文件与复核版本不一致，已停止写入。')
        // Keep reviewed documents separate from replaceable engine files across future releases.
        const last = changes.get(stamp)
        changes.delete(stamp)
        for (const [name, text] of results) {
          const doc = impact.documents.find(d => d.name === name)
          let base = none
          if (doc.action === 'edit') {
            const before = await readFile(await safePath(at, name))
            if (createHash('sha256').update(before).digest('hex') !== doc.hash) changed(name)
            base = content(before, 0o644)
          }
          const source = join(root, 'candidate', name)
          await mkdir(dirname(source), { recursive: true })
          await writeFile(source, text, { mode: 0o644, flag: 'wx' })
          const after = content(Buffer.from(text), 0o644)
          changes.set(name, { source, base, before: base, after })
          documents[name] = [after]
        }
        if (last) changes.set(stamp, last)
      }
      if (audit && !changes.size) return { ...preview, written: [] }
      await withIndexLock(at, head, async () => {
        await verify()
        await idle(at)
        await checkHead(at, head, branch)
        await checkFiles(at, changes)
        const latest = await carried()
        if (latest.held || latest.version !== now.version) throw new Stop('插件已更新，请重新预览。')
        if (reviewed && fingerprint(await inspect()) !== fingerprint(impact)) throw new Stop('项目资料已变化，请重新预览。')
        await writeBranch(at, dir, join(root, 'before'), changes, async () => {
          await checkHead(at, head, branch)
          const inspection = audit ? prior?.inspection : { id: digest, from: version,
            templates: Object.fromEntries(files.filter(templateFile).map(name => [name, changes.get(name).after])) }
          await storage.set(upgradesKey, { ...history, [receiptKey(project)]: {
            head, from, version: target, reviewedThrough: target, files: pending, documents,
            ...(inspection && { inspection }),
            ...(audit && prior?.manual && { manual: true }) } })
        })
      }, branch)
      return { ...preview, files: Object.keys({ ...pending, ...documents }), written: [...changes.keys()] }
    } finally { if (root) await rm(root, { recursive: true, force: true }) }
  }

  /** A manual sync always checks origin, even when the two visible versions match. */
  async function renew(project, link, now, agreed, recheck) {
    const at = project.path
    await checkBranch(at, 'main')
    await idle(at)
    const head = (await git(at, 'rev-parse', 'HEAD')).trim()
    if (!(await ask(at, ['remote', 'get-url', 'origin'])).ok) {
      throw new Stop('这个仓还没有远端', { once: true, tell: '先在 GitHub 建好，把 main 推上去，再同步。' })
    }
    const fetched = await ask(at, ['fetch', '-q', 'origin', '+refs/heads/main:' + remote], { timeout: 40000 })
    if (!fetched.ok) throw new Stop('没拉到远端的 main', { tell: '看看网络和 Git 登录。\n' + words(fetched.said) })
    const within = async (a, b) => (await ask(at, ['merge-base', '--is-ancestor', a, b])).ok
    const behind = !await within(remote, 'HEAD')
    if (behind && !await within('HEAD', remote)) throw new Stop('main 和远端对不上', { tell: '本地有没推的提交，远端也有新的。先合到一起再试。' })
    const base = behind ? (await git(at, 'rev-parse', remote)).trim() : head
    if ((await ask(at, ['cat-file', '-e', base + ':workflow/hive-runtime.toml'])).ok) {
      throw new Stop('远端 main 已迁移到共享引擎，请按普通代码更新接入。')
    }
    const from = await committed(at, base)
    if (!valid(from)) throw new Stop('无法识别 main 提交中的 Hive 版本', { tell: '请核对 workflow/engine/VERSION。' })
    const current = behind ? await committed(at, head) : from
    if (order(from, current) < 0 || (order(project.version, from) > 0 && order(project.version, now.version) > 0)) {
      throw new Stop('main 已有更高版本的 Hive', { tell: '已停止同步，避免降级。' })
    }
    // A second click must not re-install the same version or unstage an earlier sync.
    if (!behind && order(project.version, now.version) >= 0) return false

    const has = order(from, project.version) < 0 ? project.version : from
    const since = link.owed && order(link.owed, has) < 0 ? link.owed : has
    const todo = await steps(at, since, now.version)
    if (todo.length && !agreed) throw new Stop('有几步要你先看', { steps: todo })
    // A pending installation is already up to date. Let Git fast-forward unrelated
    // changes without resetting the index, replacing files or losing the recovery record.
    const keep = behind && order(project.version, now.version) === 0 && order(from, now.version) < 0
    await replace(at, { ...link, owed: todo.length ? since : '' }, now,
      { head, base, behind, keep, fresh: !keep && order(from, now.version) < 0, recheck })
    return true
  }

  /** Opens the chat that does what is owed. Until one is known to be open, it stays owed. */
  async function hand(project, version) {
    const { path } = project
    const link = (await links())[path]
    const todo = link?.owed ? await steps(path, link.owed, version) : []
    if (!todo.length) return
    const loose = (await waiting(path, link.files)).length ? '还没提交，' : ''
    await talk(project, '配环境。Hive 从 ' + link.owed + ' 换到了 ' + version + '，文件都换好了，在这个工作区里，' + loose + '别再跑安装脚本。' +
      '下面几版有要项目自己动手的，先逐条核实哪些已经做过，把要改的一次列给我，我点头再动。做完别提交，我自己提交。\n\n' +
      todo.map(({ version, text }) => '## ' + version + '\n\n' + text).join('\n\n')).catch(() => {
      throw new Error(project.name + ' 的文件换好了，会话没开成，或者没核实到。请先检查 Orca 里有没有新会话。')
    })
    await note(path, { ...link, owed: '' })
  }

  async function handle(input, selected) {
    const { op, target, targetKey, targetVersion } = input
    if (!selected?.key || selected.key !== input.key || selected.id !== input.id) throw new Error('当前项目已改变，请刷新。')
    if (selected.managed) throw new Error('共享入口由 Hive 插件更新，无需同步。')
    const [rows, now] = await Promise.all([projects(selected), carried()])
    if (rows.some(p => p.managed)) throw new Error('main 已接入共享引擎，请核对当前分支。')
    if (op === 'sync') return overview(rows, now)
    // Only the one main shown to the user can be opened or changed.
    const match = list => list.length === 1 && list[0].id === target &&
      list[0].key === targetKey && list[0].version === targetVersion
    const stale = 'main 工作区已变，请刷新后重试。'
    if (!match(rows)) throw new Error(stale)
    const [project] = rows
    const { path } = project
    if (op === 'sync-open') {
      await open(project)
      return overview(rows, now)
    }
    if (!['sync-go', 'sync-hand'].includes(op)) throw new Error('请刷新后再操作。')
    if (now.held) throw new Error(now.held)
    if (!valid(project.version)) throw new Error('无法识别 main 的 Hive 版本。')
    // A click covers the version that was on screen, not one that has arrived since.
    if (input.version !== now.version) throw new Error('插件已更新，请核对新版后再同步。')
    const agreed = input.confirm === true
    const link = (await links())[path] || { files: {} }
    last.delete(path)
    if (op === 'sync-hand') {
      if (!agreed || !link.owed) throw new Error('请重新核对迁移步骤。')
      await checkBranch(path, 'main')
      await hand(project, project.version)
      return overview(rows, now)
    }
    let changed = false
    try {
      changed = await renew(project, link, now, agreed, async () => {
        if (!match(await projects(selected))) throw new Stop(stale)
      })
    } catch (error) {
      const { message: why, tell, files, steps, once } = error instanceof Stop ? error : new Stop('中途出错', { tell: '请检查 main 后重试。\n' + error.message })
      // Orca rejects the entire reply if an optional diagnostic is undefined.
      last.set(path, { key: project.key, to: now.version, why, tell: tell || '',
        ...(files && { files }), ...(steps && { steps }), ...(once && { once }) })
    }
    const updated = await projects(selected)
    const [fresh] = updated
    if (updated.length !== 1 || fresh.id !== target || fresh.path !== path) throw new Error(stale)
    let error = ''
    if (last.has(path)) {
      // A failed installation can itself have changed the checkout. Show why it
      // stopped without trusting the new fingerprint for future board requests.
      last.get(path).key = fresh.key
    } else if (changed) {
      if (fresh.key !== project.key) await moved(project.key, fresh.key)
      // A chat failure still returns the new key and the remaining steps to the panel.
      if (agreed) await hand(fresh, now.version).catch(reason => { error = reason.message })
    } else if (!match(updated)) {
      throw new Error(stale)
    }
    const reply = { ...await overview(updated, now), error }
    if (last.get(path)?.once) last.delete(path) // A new project has no remote yet. The click is answered, and that is all.
    return reply
  }

  const sync = (input, selected) => {
    const reply = turn.then(() => handle(input, selected)).then(sync => ({ ok: true, sync }),
      error => ({ ok: false, error: String(error.message).slice(0, 340) }))
    turn = reply
    return reply
  }
  return Object.assign(sync, { carried, upgrade, receipt, receipts, inspections, inspected })
}
