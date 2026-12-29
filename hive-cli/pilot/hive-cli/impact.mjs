// Only the installed plugin supplies release policy and the read-only knowledge scanner.
// A model can propose text in the approved inventory. It never supplies a write path to the installer.
import { createHash } from 'node:crypto'
import { lstat, readFile, realpath } from 'node:fs/promises'
import { dirname, join, normalize, resolve, sep } from 'node:path'

export const roles = { assistant: '助理', documents: '文档管理员', pm: '产品经理', designer: '设计师',
  planner: '技术负责人', tester: '测试负责人', tpr: 'TPR 审核人' }
const owners = new Map([['knowledge', 'documents'], ['product', 'pm'], ['design', 'designer'],
  ['technical', 'planner'], ['test', 'tester']])
export const expert = area => owners.get(area)
const topics = { product: 'product', domain: 'product', prd: 'product', design: 'design', prototype: 'design',
  architecture: 'technical', env: 'technical', spec: 'technical', progress: 'technical', report: 'technical',
  quality: 'test', test: 'test' }
const legacy = '15.25.0'
const compare = (a, b) => a.localeCompare(b, 'en', { numeric: true })
export const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex')
const safe = name => typeof name === 'string' && name.length <= 300 && !/[\\:\x00-\x1f]/.test(name) &&
  name === normalize(name) && !name.startsWith('/') && !name.split('/').some(part =>
    part.startsWith('.') || /^(?:archive[ds]?|history|归档|历史|已完成|旧版|tasks?|engine|samples|vendor|node_modules|specs|research|调研)$/i.test(part)) &&
  /\.(md|markdown)$/i.test(name) && !/(?:^|\/)(?:AGENTS|CLAUDE|SKILL|knowledge)\.md$/i.test(name)
const protectedRow = row => !!row.verified || ['有冲突', '无法访问', '已确认', '不适用'].includes(row.status)
const versionPattern = /^(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}$/

export function validateCatalog(data) {
  if (data?.schema !== 1 || !data.releases || Array.isArray(data.releases) || typeof data.releases !== 'object' ||
      Object.entries(data.releases).some(([version, changes]) => !versionPattern.test(version) ||
        !Array.isArray(changes) || changes.some(c => !owners.has(c?.area) || !['before', 'check', 'notice'].includes(c.when) ||
          [c.why, c.verify].some(s => typeof s !== 'string' || !s.trim() || s.length > 300)))) {
    throw new Error('插件的升级影响清单格式有误，请核对发行包。')
  }
  return data.releases
}

function migrationArea(text) {
  if (/知识库|规范文档|文档目录/.test(text)) return 'knowledge'
  if (/架构|技术设计|接口规范/.test(text)) return 'technical'
  if (/设计|交互|原型|design|prototype/i.test(text)) return 'design'
  if (/测试|验收|qa-inc|quality|test/i.test(text)) return 'test'
  if (/PRD|需求|产品|业务规则|rules?/i.test(text)) return 'product'
  if (/规则|规范/.test(text)) return 'knowledge'
  return 'technical'
}

export async function assess({ home, path, from, to, files, steps, exec, git, audit = false, after = false, bundled = to }) {
  const raw = await readFile(join(home, 'pilot/hive-cli/upgrade-impact.json'), 'utf8').catch(error => {
    if (error.code === 'ENOENT' && compare(to, legacy) < 0) return
    throw new Error('缺少升级影响清单，请检查插件安装。')
  })
  const index = raw ? validateCatalog(JSON.parse(raw)) : {}
  if (compare(to, legacy) >= 0) {
    const notes = await readFile(join(home, 'MIGRATIONS.md'), 'utf8')
    const versions = [...notes.matchAll(/^## (\d+\.\d+\.\d+)\s*$/gm)].map(match => match[1])
    if (!index[to] || versions.some(v => compare(v, legacy) >= 0 && compare(from, v) < 0 && compare(v, to) <= 0 && !index[v])) {
      throw new Error('升级影响清单未覆盖所跨版本，请核对插件。')
    }
  }
  const checks = Object.keys(index).filter(v => compare(from, v) < 0 && compare(v, to) <= 0)
    .sort(compare).flatMap(version => index[version].map(c => ({ ...c, version })))
  for (const step of steps) {
    checks.push({ version: step.version, area: migrationArea(step.text), when: 'before',
      why: step.about || '有项目侧迁移要求', verify: '逐条核实迁移说明，需要本人或外部操作时先暂停。' })
  }
  const declared = checks.some(c => c.when !== 'notice')
  // A changed output template needs attention even if that release has no manual commands.
  const templates = files.filter(name => /^workflow\/engine\/templates\/[^/]+\.md$/.test(name))
  for (const name of templates) {
    const id = name.split('/').at(-1).slice(0, -3)
    if (['entry', 'samples-README'].includes(id)) continue // Installer boilerplate, not an output owned by a role.
    const area = Object.hasOwn(topics, id) ? topics[id] : 'knowledge'
    checks.push({ version: to, area, when: 'check', why: '模板变化 · ' + name.split('/').at(-1),
      verify: '核对在用原件与新版要求，保留历史成果和已定结论。' })
  }
  if (!audit && !checks.some(c => c.when !== 'notice')) return { needs: false, checks, people: [], documents: [] }

  const tool = join(home, 'template/workflow/engine/tools/knowledge.py')
  const result = await exec('python3', ['-IB', tool, 'check', '--json'], { cwd: path, timeout: 30000 })
  if (!result.ok) throw new Error('无法完成知识库盘点。请在「知识库」检查项目目录或插件安装。')
  const lib = JSON.parse(result.out)
  for (const c of checks) if (lib.ui === false && c.area === 'design' && c.when === 'check') {
    c.when = 'notice'
    c.verify = '本项目已设置为无界面，跳过交互规范和原型。'
  }
  const relevant = checks.filter(c => c.when !== 'notice')
  if (!audit && !relevant.length) return { needs: false, checks, people: [], documents: [] }
  const areas = new Set(relevant.map(c => c.area))
  // Only a separate manual check can cover the whole library. After an upgrade the
  // authorized scope stays limited to the effects of that installation.
  if (audit && !after) areas.add('knowledge')
  const consult = [...new Set([...areas].map(expert).filter(id => id !== 'documents'))]
  const required = [...new Set(relevant.filter(c => c.when === 'before' && c.area !== 'knowledge').map(c => owners.get(c.area)))]
  const names = new Map(), warnings = [...lib.issues]
  const missing = new Set([...lib.missingFiles, ...lib.files])
  const locked = new Set()
  for (const item of [...lib.standards, ...lib.items]) {
    if (protectedRow(item)) locked.add(item.source)
    // Ambiguous alternatives need an owner to identify the original.
    for (const path of item.candidates || []) locked.add(path)
  }
  const include = (name, area) => {
    if (!safe(name) || names.has(name)) return
    const optional = !areas.has('knowledge') && !areas.has(area)
    if (optional && name !== lib.entry) return
    names.set(name, { name, area, action: locked.has(name) || optional || lib.readOnly || lib.partial ? 'read' :
      missing.has(name) ? 'add' : 'edit' })
  }
  const standards = lib.standards.filter(row => row.status !== '不适用' && !(lib.ui === false && topics[row.id] === 'design'))
  for (const row of standards) {
    const area = topics[row.id] || 'knowledge'
    if (row.source) include(row.source, area)
    else if (missing.has(row.target)) include(row.target, area)
    if ((areas.has('knowledge') || areas.has(area)) && (protectedRow(row) || row.source?.startsWith('https://'))) {
      warnings.push(row.title + ' · ' + row.status + '，保留原件。')
    }
  }
  if (areas.has('knowledge') && missing.has(lib.directory + '/README.md')) include(lib.directory + '/README.md', 'knowledge')
  include(lib.entry, 'knowledge')
  for (const file of lib.items) {
    if (file.kind !== 'document' || !file.source.startsWith(lib.directory + '/')) continue
    // A matching word in a reference's filename alone does not make it a current team original.
    if (audit && !file.status && !/\/(?:prd|spec|design|rules?|quality|test)\.md$/i.test(file.source)) continue
    if (!/(规则|规范|设计|需求|验收|测试|(?:^|\/)(?:prd|spec|design|rules?|quality|test)(?:[./_-]|$))/i.test(file.source)) continue
    const area = migrationArea(file.source)
    if (lib.ui === false && area === 'design') continue
    include(file.source, area)
  }
  const documents = [...names.values()].sort((a, b) => a.name.localeCompare(b.name))
  for (let start = 0; start < documents.length; start += 80) {
    const batch = documents.slice(start, start + 80)
    const paths = batch.map(d => d.name)
    const dirty = new Set((await git(path, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--', ...paths))
      .split('\0').filter(Boolean).map(line => line.slice(3)))
    const tracked = new Map((await git(path, 'ls-files', '--stage', '-z', '--', ...paths))
      .split('\0').filter(Boolean).map(line => [line.slice(line.indexOf('\t') + 1), line.split(/[ \t]/)]))
    for (const doc of batch) {
      const file = join(path, doc.name)
      const info = await lstat(file).catch(error => { if (error.code !== 'ENOENT') throw error })
      const indexed = tracked.get(doc.name)
      if (info && (!info.isFile() || info.nlink !== 1 || await realpath(file) !== file || info.size > 1024 * 1024)) {
        throw new Error('请核对原件的文件类型、大小或链接。' + doc.name)
      }
      const bytes = info && await readFile(file)
      doc.hash = bytes ? createHash('sha256').update(bytes).digest('hex') : ''
      const trackedHash = bytes && createHash('sha1').update('blob ' + bytes.length + '\0').update(bytes).digest('hex')
      if (audit && dirty.has(doc.name)) doc.local = true
      if (dirty.has(doc.name) || (doc.action === 'add' ? info || indexed :
        !bytes || indexed?.[0] !== '100644' || trackedHash !== indexed[1] || indexed[2] !== '0' || (info.mode & 0o111))) doc.action = 'read'
    }
  }
  const inventory = {}
  if (audit) {
    inventory.templates = templates
    inventory.standards = standards.map(({ title, status, source, issues }) => ({
      title, status, source: safe(source) ? source : source?.startsWith('https://') ? '远程原件' : '',
      issues: (issues || []).slice(0, 3).map(s => s.slice(0, 240))
    }))
    inventory.issues = lib.issues.slice(0, 6)
    if (after) {
      if (lib.partial || lib.readOnly) inventory.hold = '资料盘点不完整或目录只读，请先核对知识库。'
      if (!relevant.length || !documents.some(d => d.hash && (areas.has('knowledge') || areas.has(d.area)))) {
        return { needs: false, checks, people: [], documents: [], stamp: lib.stamp, ...inventory }
      }
    }
    // Compare against the installed plugin, never a locally edited template or a project script.
    const ids = Object.keys(topics).filter(id => (lib.ui !== false || topics[id] !== 'design') &&
      (!after || areas.has('knowledge') || areas.has(topics[id])) &&
      (standards.some(row => row.id === id) || documents.some(d => d.area === topics[id])))
    inventory.references = []
    for (const id of ids) {
      const name = 'workflow/engine/templates/' + id + '.md'
      const bytes = await readFile(join(home, 'template', name)).catch(e => { if (e.code !== 'ENOENT') throw e })
      if (bytes) inventory.references.push({ name, hash: createHash('sha256').update(bytes).digest('hex') })
    }
    // With a newer plugin, the current branch has not opted in to its templates.
    // Compare only against exact release bytes for the project's version.
    if (bundled !== to) {
      const legacyFiles = await readFile(join(home, 'pilot/hive-cli/legacy-files.json'), 'utf8').then(JSON.parse, () => null)
      const unverified = inventory.references.filter(({ name, hash }) => !legacyFiles?.files?.[name]?.['-' + hash]?.includes(to))
      if (!legacyFiles?.source?.[to] || unverified.length) {
        inventory.hold = '无法确认内置模板适用于当前 Hive ' + to + '。请在「升级」中核对新版要求，升级后再交办。'
        return { needs: false, checks, people: [], documents: [], stamp: lib.stamp, ...inventory }
      }
    }
  }
  // Only future outputs will use this template. A missing starter by itself is not a reason to dispatch.
  if (!declared && !lib.partial && !warnings.length && !documents.some(d => d.hash && (areas.has(d.area) || areas.has('knowledge')))) {
    for (const c of relevant) {
      c.when = 'notice'
      c.verify = '未发现对应的在用原件。今后生成的文件将使用新模板。'
    }
    return { needs: false, checks, people: [], documents: [], stamp: lib.stamp, ...inventory }
  }
  const possible = documents.filter(d => d.action === 'edit').map(d => expert(d.area))
  const people = ['assistant', ...new Set([...[...areas].map(expert), ...possible]), 'tpr']
  return { needs: true, checks, people, consult, required, templates, documents, directory: lib.directory, stamp: lib.stamp, ...inventory,
    warnings: [...new Set(warnings)].slice(0, 12), manual: steps.map(step => step.version) }
}

// A knowledge status alone is not evidence that this release affected an original.
// Only hand off the same, still editable originals the user saw in the preview.
export function afterUpgrade(previous, current, reviewed) {
  const counts = {}
  for (const row of current.standards) {
    if (['已确认', '有原型', '未建立'].includes(row.status)) continue
    counts[row.status] = (counts[row.status] || 0) + 1
  }
  const note = Object.entries(counts).map(([label, count]) => count + ' 项' + label).join('、')
  const outcome = (state, text) => ({ state, text, note })
  if (current.hold) return outcome('incomplete', current.hold)
  if (reviewed) return outcome('reviewed', '升级后已复查，原委托已通过 TPR 审核。')
  if ((previous.needs && previous.stamp !== current.stamp) || (current.needs && !previous.needs) || current.documents.some(d =>
    !previous.documents.some(p => p.name === d.name && p.hash === d.hash && p.action === d.action && p.area === d.area))) {
    return outcome('incomplete', '升级期间资料发生变化，请重新检查适配。')
  }
  if (!current.needs) return outcome('clear', '已自动检查，本次升级无需适配文档。')
  if (!current.documents.some(d => d.action === 'edit')) {
    return outcome('protected', '受影响的原件仅供核对，已保留原样。请在知识库中确认。')
  }
  return outcome('needed', '已发现受影响的在用资料，可从「检查适配」交给助理。')
}

// Build a local candidate from exact anchors. Never accept a shell command, a whole-file replacement,
// a deletion or a model-supplied destination. Candidates are checked again under the worktree lock.
export async function candidate(path, impact, plan, edits) {
  const results = new Map()
  if (!Array.isArray(edits) || edits.length > 24 || !Array.isArray(plan)) throw new Error('未收到可验证的文档改动。')
  for (const edit of edits) {
    const doc = impact.documents.find(d => d.name === edit?.name && ['edit', 'add'].includes(d.action))
    if (!doc || !safe(doc.name) || !plan.some(x => x.name === doc.name) ||
        typeof edit.before !== 'string' || typeof edit.after !== 'string' || !edit.after.trim() ||
        edit.before === edit.after || edit.before.length > 1600 || edit.after.length > 3200 ||
        /[\x00]|<!--\s*\/?hive:|<\s*(script|iframe|object|embed)\b|(?:javascript|data):/i.test(edit.after)) {
      throw new Error('候选改动超出已审核的原件或范围，请核对适配方案。')
    }
    const file = join(path, doc.name)
    let next = results.get(doc.name)
    if (doc.action === 'add') {
      if (next || edit.before || await lstat(file).then(() => true, e => e.code !== 'ENOENT')) throw new Error('新增文件的位置有变化，请重新预览。')
      if (!/待(?:核实|确认|补充)/.test(edit.after)) throw new Error('新增资料需标明待核实，不能代替负责人确认。')
      next = edit.after
    } else {
      if (!next) {
        if (await realpath(file) !== file) throw new Error('原件位置已变，请重新预览。')
        const bytes = await readFile(file)
        if (createHash('sha256').update(bytes).digest('hex') !== doc.hash) throw new Error('原件已变，请重新预览。')
        next = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
      }
      const at = next.indexOf(edit.before)
      if (!edit.before.trim() || at < 0 || at !== next.lastIndexOf(edit.before) ||
          (next.trim() === edit.before.trim() && !edit.after.includes(edit.before))) {
        throw new Error('找不到唯一的局部修改位置，已保留原件。' + doc.name)
      }
      next = next.slice(0, at) + edit.after + next.slice(at + edit.before.length)
    }
    for (const [, url] of edit.after.matchAll(/\]\(([^)\s]+)\)/g)) {
      if (url.startsWith('#') || edit.before.includes('](' + url + ')')) continue
      const target = resolve(dirname(file), decodeURIComponent(url.split('#')[0]))
      if (/^[a-z]+:/i.test(url) || !target.startsWith(path + sep) ||
          (!plan.some(x => join(path, x.name) === target) && await realpath(target).catch(() => '') !== target)) {
        throw new Error('新增的文档引用不可验证。' + doc.name)
      }
    }
    results.set(doc.name, next)
  }
  if (plan.some(p => !results.has(p.name))) throw new Error('候选改动缺少已审核的文件。')
  const proof = digest([...results])
  return { results, proof }
}
