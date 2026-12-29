// Only an explicit click can sync. Status reads and old project responses cannot trigger a write.
window.hiveSync = ({ state, el, button, glyph, request, show, dialog, renewed, busy, recheck }) => {
  const node = el('section', 'sync')
  const section = el('section', 'form sync-settings')
  node.setAttribute('aria-label', '同步 Hive')
  section.setAttribute('aria-label', '同步 Hive')
  let data, stale = false, error = '', running = '', generation = 0, checked = false

  function reset() {
    generation++
    data = undefined
    error = running = ''
    stale = checked = false
    draw()
  }

  const load = () => run('sync')
  async function run(op, p, confirm = false) {
    const key = state.project?.key
    if (state.project?.managed || !key || running || p && p !== data?.projects[0]) return
    const turn = ++generation
    const current = () => turn === generation && key === state.project?.key
    const args = p && { target: p.id, targetKey: p.key, targetVersion: p.version, version: data.version, confirm }
    running = op
    error = ''
    stale = checked = false
    if (p) busy(true)
    draw()
    try {
      const reply = await request(op, args)
      if (!current()) return
      data = reply.sync
      const main = data.projects[0]
      stale = main?.state === 'blocked' && main.id === state.project.id && main.key !== key
      error = stale ? '同步中断，工作区已变化。' : data.error || ''
      checked = op === 'sync-go'
    } catch (reason) {
      if (!current()) return
      stale = reason.recheck
      error = reason.message
      data = undefined
    } finally {
      if (p) busy(false)
      if (turn === generation) {
        running = ''
        if (!current()) reset()
        else draw()
      }
    }
    const fresh = data?.projects[0]
    if (!fresh || !current() || !checked) return
    if (fresh.state === 'ask') sheet(fresh)
    if (p && (fresh.key !== p.key || fresh.version !== p.version) && !['blocked', 'ask'].includes(fresh.state)) {
      await renewed({ id: fresh.id, key: fresh.key, version: fresh.version })
    }
  }

  const actions = { pending: '查看改动', owed: '查看步骤', ask: '确认迁移', blocked: '查看原因' }
  function status(p, inSettings) {
    if (!p || running || stale) return
    const text = {
      due: inSettings && '仓内引擎有可用更新。',
      pending: 'main 有 ' + (p.files?.length || 0) + ' 项 Hive 改动待提交',
      owed: 'main 的 Hive 迁移步骤待处理',
      ask: '同步前需确认迁移步骤',
      blocked: '未同步，' + p.why,
      aside: inSettings && '上次同步的改动尚未合入 main。',
      newer: inSettings && 'main 的 Hive 版本更高，保留现有版本。',
      done: inSettings && checked && '已检查 main，Hive 版本一致。'
    }[p.state]
    if (!text) return
    const tone = p.state === 'blocked' ? 'warn' : p.state === 'done' ? 'good' : ''
    return el('div', 'flex sync-status ' + tone, el('span', 'fill', text),
      actions[p.state] && button(actions[p.state], 'link', () => sheet(p)))
  }

  // Step notes are written in Markdown for people and agents. Only the words matter here.
  const plain = text => text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/\*\*|`/g, '').replace(/^项目侧要你动手[：:]?\s*/, '')
  function files(all) {
    const kinds = { 引擎: [], skill: [], 其他: [] }
    for (const name of all) kinds[name.startsWith('workflow/engine/') ? '引擎' : /^\.(claude|agents)\/skills\//.test(name) ? 'skill' : '其他'].push(name)
    return Object.entries(kinds).filter(([, list]) => list.length).map(([kind, list]) =>
      fold(kind + ' · ' + list.length + ' 份', el('ul', '', list.sort().map(name => el('li', '', name))), all.length < 9))
  }
  function fold(title, body, open) {
    const box = el('details', '', el('summary', '', title), body)
    box.open = open
    return box
  }

  function sheet(p) {
    if (p !== data?.projects[0] || running) return
    const act = (label, op, confirm = false, cls = 'primary') => button(label, cls, () => {
      dialog.close()
      return run(op, p, confirm)
    })
    const visit = act('打开 main 工作区', 'sync-open', false, p.state === 'pending' ? 'primary' : 'secondary')
    const cancel = button('取消', 'secondary', () => dialog.close())
    const steps = () => p.steps.map(({ version, text }) => fold(version, el('p', '', plain(text)), p.steps.length === 1))
    const [title, words, body, tools] = {
      pending: () => ['Hive ' + p.version + ' 已同步', '请在 main 工作区检查以下改动，自行提交和推送。', files(p.files), [visit]],
      ask: () => ['确认同步到 main', 'Hive ' + p.version + ' → ' + data.version + '。同步后将打开会话核对以下步骤，等你确认后再执行。',
        steps(), [cancel, act('同步并打开会话', 'sync-go', true)]],
      owed: () => ['核对迁移步骤', '文件已同步。请先检查 Orca 中是否已有迁移会话，避免重复开启。',
        steps(), [cancel, act('打开会话', 'sync-hand', true)]],
      blocked: () => ['未能同步到 main', [p.why, p.tell].filter(Boolean).join('。'), files(p.files || []), [visit, act('重试', 'sync-go')]]
    }[p.state]()
    show(el('div', 'form sync-sheet', el('div', 'bar', el('h2', 'fill', title), glyph('关闭', 'close', () => dialog.close())),
      el('div', 'field', p.name, el('small', '', p.path)), el('p', 'hint', words), body, el('div', 'tools finish', tools)))
  }

  function draw() {
    const p = data?.projects[0]
    const feedback = () => !!error && el('div', 'flex bad sync-status', el('span', 'fill', error),
      stale ? button('重新核对', 'link', recheck) : button('重新检查', 'link', load))
    const pending = status(p, false)
    node.replaceChildren(...[pending, feedback()].filter(Boolean))
    const label = { 'sync-go': '正在同步…', 'sync-hand': '正在打开…', 'sync-open': '正在打开…' }[running] || '同步到 main'
    const action = button(label, 'secondary', () => p?.state === 'ask' ? sheet(p) : run('sync-go', p))
    action.disabled = !!(running || !p || data.held || error)
    const target = el('div', 'fill', p ? p.name + ' · main' : 'main',
      el('small', '', p?.version ? 'Hive ' + p.version : error ? '检查失败' : data ? '工作区不可用' : '正在检查…'))
    if (p) target.title = p.path
    const message = el('div', 'sync-feedback', feedback(), status(p, true))
    message.setAttribute('role', 'status')
    const active = state.board?.work?.rows?.filter(r => r.id.startsWith('job:') && !r.closed)
    if (active?.length) message.append(el('p', 'warn', '本机有 ' + active.length + ' 笔未结委托。同步前请在「进行中」核对还在用引擎的会话。'))
    const hint = data?.held || '先拉取 origin/main，改动留在本地 main 待提交。' +
      (p && p.id !== state.project?.id ? '开发分支保持不变。' : '')
    section.replaceChildren(el('h2', '', '同步 Hive'),
      el('div', 'setting-list',
        el('div', 'setting-row', el('span', 'fill', '插件内置'), el('span', 'muted', data?.version ? 'Hive ' + data.version : '—')),
        el('div', 'setting-row sync-row', target, action)),
      message, el('p', 'hint', hint))
  }

  draw()
  return { node, load, reset, get section() {
    if (!data && !error && !running) load()
    return section
  } }
}
