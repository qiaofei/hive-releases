// Private originals are stored by the host, outside both the checkout and Lark.
// These records never enter duty intake. A confirmed handover takes a snapshot.
import { createHash, randomUUID } from 'node:crypto'

const states = {
  待办: ['待办', '进行中', '已阻塞'],
  Bug: ['待修复', '修复中', '待验证'],
  需求: ['待确认', '已确认', '进行中', '在测', '待验证'],
  调研: ['待调研', '调研中', '待验证'],
  想法: ['提案', '考虑中', '暂缓'],
  沟通: ['待提问', '等回复'],
  记忆: ['已记住']
}
const simple = new Set(['想法', '沟通', '记忆'])
const id = () => randomUUID().replaceAll('-', '')
const keyOf = p => 'notebook.v1.' + createHash('sha256').update(JSON.stringify([p.repo, p.path, p.branch])).digest('hex')
const changed = '这条记录已修改或归档，请刷新后核对。'
const unreadable = '本机记录未能读全。请重新读取，原件保留。'
const check = (yes, why = '请核对本机记录。') => { if (!yes) throw new Error(why) }

function text(value, max) {
  check(typeof value === 'string' && [...value].length <= max && !value.includes('\u0000'), '请核对本机记录的内容和长度。')
  return value.trim()
}
function details(kind, values) {
  check(Object.hasOwn(states, kind) && values && typeof values === 'object')
  const body = text(values.body, kind === '记忆' ? 500 : 1600)
  check(body, '先写下要记的内容。')
  const context = kind === '记忆' ? '' : text(values.context ?? '', 1000)
  const state = values.state || states[kind][0]
  check(states[kind].includes(state))
  const level = simple.has(kind) || kind === '调研' ? '' : values.level ?? '中'
  check(!level || ['高', '中', '低'].includes(level))
  const due = simple.has(kind) ? '' : text(values.due ?? '', 10)
  check(!due || /^\d{4}-\d\d-\d\d$/.test(due) && Number.isFinite(Date.parse(due)) &&
    new Date(due).toISOString().startsWith(due), '请核对截止日期。')
  const title = [...body.split(/\r?\n/, 1)[0]].slice(0, 90).join('')
  return { kind, title, body, context, state, due, level }
}

function brief(item) {
  const { key, ref, title, kind, state, due, level, fingerprint, closed, updated } = item
  return { key, ref, title, kind, state: closed ? kind === '记忆' ? '已归档' : '已完成' : state, due, level, fingerprint,
    history: !!closed, updated, personal: true, workRow: key, handling: 'work' }
}
const digest = book => ({ version: book.version, rows: book.rows.map(brief) })
export function notebook(storage) {
  async function read(p) {
    const value = await storage.get(keyOf(p))
    if (value == null) return { version: 0, rows: [] }
    check(Number.isSafeInteger(value.version) && Array.isArray(value.rows) &&
      new Set(value.rows.map(r => r.key)).size === value.rows.length, unreadable)
    for (const r of value.rows) {
      check(/^local:[0-9a-f]{32}$/.test(r.key) && /^[0-9a-f]{32}$/.test(r.fingerprint) &&
        typeof r.closed === 'boolean' && typeof r.title === 'string' && Array.isArray(r.entries), unreadable)
      details(r.kind, r)
    }
    return value
  }
  async function list(p) {
    try { return digest(await read(p)) }
    catch { return { issue: unreadable, rows: [] } }
  }
  async function snapshot(p, key, fingerprint) {
    const item = (await read(p)).rows.find(row => row.key === key)
    check(item && !item.closed && item.kind !== '记忆' && item.fingerprint === fingerprint, changed)
    const { ref, kind, title, body, context, state, level, due } = item
    return { key, ref, kind, title, body, context, state, level, due, fingerprint }
  }
  // The worker serializes writes. Compare the version of this original, not the whole list.
  async function handle(p, input) {
    const book = await read(p)
    const { op, noteId: key, action, revision, values } = input
    check(typeof key === 'string' && /^local:[0-9a-f]{32}$/.test(key))
    const current = book.rows.find(row => row.key === key)
    if (op === 'note-read') {
      check(current, changed)
      return { note: current, choices: states[current.kind] }
    }
    check(op === 'note-save' && input.confirm === true && !p.taskCopy)
    const at = new Date().toISOString()
    let item, label
    if (action === 'create') {
      check(!current, '这条记录已保存，请刷新后查看。')
      const data = details(input.kind, values)
      const ref = (data.kind === '记忆' ? '记忆-' : '本机-') + key.slice(6, 14).toUpperCase()
      item = { ...data, ref, key, closed: false, entries: [] }
      label = '记下' + data.kind
    } else {
      check(current && current.fingerprint === revision, changed)
      item = { ...current }
      if (action === 'edit') {
        check(!current.closed, changed)
        Object.assign(item, details(current.kind, values))
        label = item.state === current.state ? '编辑记录' : current.state + ' → ' + item.state
      } else if (action === 'close' || action === 'reopen') {
        check(current.closed === (action === 'reopen'), changed)
        item.closed = action === 'close'
        label = item.closed ? item.kind === '记忆' ? '归档记忆' : '手动办结' : '重新打开'
      } else check(false)
    }
    const summary = action === 'close' ? text(input.summary ?? '', 600) : ''
    item.fingerprint = id()
    item.updated = at
    item.entries = [{ at, label, summary }, ...item.entries]
    const next = { version: book.version + 1, rows: [item, ...book.rows.filter(r => r.key !== key)] }
    await storage.set(keyOf(p), next)
    return { notebook: digest(next), note: item, choices: states[item.kind] }
  }
  return { handle, list, snapshot }
}
