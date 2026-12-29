// A click syncs the Hive this plugin carries to the selected repository's main workspace.
// Reading status never fetches or writes, even for projects linked by an older plugin.
// What can be checked is checked before anything moves. Work that is not committed is never overwritten.
import { createHash } from 'node:crypto'
import { copyFile, lstat, mkdir, mkdtemp, open as openFile, readFile, realpath, rename, rm, rmdir, stat, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, normalize } from 'node:path'

// What is remembered of each project, by its path:
//   files  every content this plugin may have left in it, by file name
//   put    the last version installed, which may have moved to a pull request
//   owed   nobody has been handed the steps of the versions after this one yet
const linkKey = 'linkedProjects'
const stamp = 'workflow/engine/VERSION' // Written last, so a project stopped halfway still counts as the old version.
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

/** The git blob id and mode of a file. A folder, or one reached through a link, is something else and matches nothing. */
async function blob(path) {
  const found = await lstat(path).catch(() => null)
  if (!found) return none
  if (!found.isFile() || await realpath(path) !== path) return 'elsewhere'
  const data = await readFile(path)
  const hash = createHash('sha1').update('blob ' + data.length + '\0').update(data).digest('hex')
  return entry(hash, found.mode & 0o100 ? '100755' : '100644')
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
    await copyFile(source, target + '.new') // It comes from another disk, so it cannot simply be moved.
    await rename(target + '.new', target)
  })
}

/** `home` is the folder that holds this plugin's `template/`. `projects(selected)` lists this repo's main workspaces,
 * `moved(old, fresh)` hears that one has new content, `open(project)` shows it and `talk(project, words)` starts a chat there. */
export function syncs({ storage, home, exec, projects, moved, open, talk }) {
  const last = new Map() // Keep an unanswered question or a failed attempt until a retry.
  let turn = Promise.resolve()

  // Hooks of the project are for people's own commits and must not run here.
  const ask = (at, args, more) => exec('git', ['--literal-pathspecs', '--no-optional-locks', '-c', 'core.hooksPath=/dev/null', ...args],
    { cwd: at, env: { GIT_TERMINAL_PROMPT: '0' }, ...more })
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
    return { version, working, held: released ? '' : '这份插件还在开发，合进 main 以后才往项目里换。' }
  }

  /** What each version after `from` asks people to do by hand, oldest first. See the top of MIGRATIONS.md. */
  async function steps(from, to) {
    const text = await readFile(join(home, 'MIGRATIONS.md'), 'utf8')
    return text.split(/^(?=## \d+\.\d+\.\d+\s*$)/m).slice(1).map(part => {
      const [, version, body] = /^## (\S+)([^]*)$/.exec(part)
      return { version, body, text: (/\*\*项目侧要你动手\*\*[^]*/.exec(body)?.[0] || body).trim() }
    }).filter(({ version, body }) => order(from, version) < 0 && order(version, to) <= 0 && !calm.test(body))
      .reverse().map(({ version, text }) => ({ version, text }))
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
      const todo = link.owed ? await steps(link.owed, version) : []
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
  async function build(at, dir, base, now) {
    await git(at, 'clone', '-q', '--shared', '--no-checkout', '--single-branch', '--no-tags', at, dir)
    await git(dir, 'sparse-checkout', 'set', '--no-cone', ...places)
    const out = await ask(dir, ['checkout', '-q', '--detach', base])
    // A partial or shallow clone may not have all of it yet. Git can leave those files out and still call that done.
    if (!out.ok || await git(dir, 'ls-files', '--deleted')) {
      throw new Stop('main 的文件没取齐', { tell: '在它的 main 工作区拉一次代码再试。\n' + words(out.said) })
    }
    const made = await exec('bash', [join(home, 'template/workflow/engine/install.sh'), dir], { env: { WF_SKIP_TABLE_INIT: '1' }, timeout: 60000 })
    if (!made.ok) throw new Stop('安装脚本没跑成', { tell: words(made.said) })
    // An installed plugin has no git history to name, and must not borrow that of a folder around it.
    if (!now.working) await writeFile(join(dir, stamp), now.version + ' plugin\n')
    await git(dir, 'add', '-A', '--sparse')
    return diff(dir, '--cached', 'HEAD')
  }

  async function checkHead(at, expected) {
    await checkMain(at)
    if ((await git(at, 'rev-parse', 'HEAD')).trim() !== expected) throw new Stop('main 已有新提交，请刷新后重试')
  }

  // Git locks the index during checkout and merge. Take the same worktree-specific lock
  // while placing installer files ourselves, so a checkout cannot switch branches midway.
  async function withIndexLock(at, head, work) {
    const lock = (await git(at, 'rev-parse', '--path-format=absolute', '--git-path', 'index.lock')).trimEnd()
    const handle = await openFile(lock, 'wx').catch(error => { throw new Stop('git 没做成', { tell: error.message }) })
    try {
      await checkHead(at, head)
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

  async function checkMain(at) {
    if (await lstat(join(at, 'workflow/hive-runtime.toml')).catch(error => {
      if (error.code !== 'ENOENT') throw error
    })) throw new Stop('已接入共享引擎，停止旧版同步。')
    if ((await ask(at, ['symbolic-ref', '--short', 'HEAD'])).out.trim() !== 'main') throw new Stop('工作区已经不在 main 上')
  }

  /** A manual sync always checks origin, even when the two visible versions match. */
  async function renew(project, link, now, agreed, recheck) {
    const at = project.path
    await checkMain(at)
    await idle(at)
    const head = (await git(at, 'rev-parse', 'HEAD')).trim()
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
    const todo = await steps(since, now.version)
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
    const todo = link?.owed ? await steps(link.owed, version) : []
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
      await checkMain(path)
      await hand(project, project.version)
      return overview(rows, now)
    }
    let changed = false
    try {
      changed = await renew(project, link, now, agreed, async () => {
        if (!match(await projects(selected))) throw new Stop(stale)
      })
    } catch (error) {
      const { message: why, tell, files, steps } = error instanceof Stop ? error : new Stop('中途出错', { tell: '请检查 main 后重试。\n' + error.message })
      // Orca rejects the entire reply if an optional diagnostic is undefined.
      last.set(path, { key: project.key, to: now.version, why, tell: tell || '',
        ...(files && { files }), ...(steps && { steps }) })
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
    return { ...await overview(updated, now), error }
  }

  return (input, selected) => {
    const reply = turn.then(() => handle(input, selected)).then(sync => ({ ok: true, sync }),
      error => ({ ok: false, error: String(error.message).slice(0, 340) }))
    turn = reply
    return reply
  }
}
