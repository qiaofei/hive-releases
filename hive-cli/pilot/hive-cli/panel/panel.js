(() => {
  'use strict'
  const desk = document.querySelector('#desk')
  const top = document.querySelector('#top')
  const list = document.querySelector('#list')
  const notice = document.querySelector('#notice')
  const footer = document.querySelector('#composer')
  const dialog = document.querySelector('#dialog')
  const tabs = { mine: '等我处理', work: '进行中', sent: '派出去的', version: '项目版本' }
  const mainTabs = ['mine', 'work', 'sent']
  const priorities = {
    mine: ['AI 等你回话', '有人在催', '到期和逾期', '受阻和退回', '等我回复', '等我看回复', '等我验收', '待补交付', '修好了，等你看', '待测试', '待复测', '待处理 Bug', '我的待办', '可开工', '待确认需求', '知会', '调研', '往期等我验收', '以后的需求', '待补内容'],
    work: ['受阻和退回', '需求', 'Bug', '待办', '等对方确认', '等前置'],
    sent: ['逾期', '等我确认', '待补交付', '待接手', '对方在办', '等对方回复', '我提的 Bug', '已发出', '待补内容'],
    version: ['版本节点', '链路', '阻塞', '验收未过', '待确认', '已确认', '进行中', '待测试', '待验收', '本版 Bug', '关联待办', '已验收', '不做', '往期待验收']
  }
  const labels = { start: '开始做', deliver: '交付结果', accept: '确认通过', return: '退回', confirm: '认下需求',
    discuss: '和 AI 讨论', handle: '交给助理', explore: '请 Hive 探索',
    reply: '回复', ask: '追问', close: '关掉', nudge: '催一下', note: '备注', state: '改状态', later: '换版本', delete: '删掉', inspect: '查进度', develop: '交给 Hive 开发',
    test: '请 Hive 复测', fix: '请 Hive 修复', chat: '新建 Hive 会话', todo: '记待办', question: '问同事', idea: '记想法', bug: '记 Bug' }
  const quickRecords = {
    idea: { table: '调研', label: '想法描述', hint: '有什么值得试试的想法？' },
    todo: { table: '待办', label: '待办事项', hint: '写下需要完成的事…' },
    bug: { table: 'Bug与优化', label: '问题描述', hint: '做了什么，出现了什么问题？' },
    question: { table: '沟通', label: '问题', hint: '想请同事确认什么？' }
  }
  const caption = (action, row) => row.kind === '节点' ? '改日期' : action === 'state' && row.dated ? '改状态或日期'
    : action === 'later' && halfway(row) ? '接着挪完'
    : action === 'test' && row.kind === '需求' ? '请 Hive 测试' : labels[action] // Only a fixed bug is tested a second time.
  const halfway = row => row.note === '从需求池挪了一半'
  // On this machine only, so a panel that was closed brings back an unsent line and what was folded away.
  const shelf = (() => {
    try { return JSON.parse(localStorage.getItem('hive-cli.desk')) || {} } catch { return {} }
  })()
  const drafts = new Map()
  for (const [key, draft] of Array.isArray(shelf.drafts) ? shelf.drafts : []) {
    // Move a line destined for a table in the previous version into that form, away from the chat input.
    const { kind, text, fields = {} } = draft
    if (Object.hasOwn(quickRecords, kind)) {
      drafts.set(key + kind, { text: '', fields: { [kind]: { ...fields[kind], text } } })
    } else drafts.set(key, { ...draft, fields })
  }
  const folds = { ...shelf.folds }
  function store() {
    try {
      const pending = [...drafts].filter(([, d]) => d.text || Object.values(d.fields).some(f => f.text))
      localStorage.setItem('hive-cli.desk', JSON.stringify({ drafts: pending, folds, handed: shelf.handed }))
    } catch { /* Without storage they last as long as the panel. */ }
  }
  // Nothing in these is pressing. They start folded, and what starts folded is not in the number on its tab.
  const folded = new Set(['mine/调研', 'mine/知会', 'mine/修好了，等你看', 'mine/往期等我验收', 'mine/以后的需求', 'version/本版 Bug', 'version/链路', 'version/已验收', 'version/不做', 'version/往期待验收', 'mine/待补内容', 'sent/待补内容', 'sent/已发出', 'work/近七天交件'])
  const state = { project: null, board: null, tab: 'mine', dutyFilter: '', query: '', searching: false, session: null, agents: [],
    busy: false, stale: false, loading: false, at: 0, tried: 0, page: 'desk' }
  const opened = new Set(), facts = new Map() // Rows left open, by view and row, and what was read for them.
  const openNow = row => [...opened].some(mark => mark.endsWith('/' + row))
  const held = new Map() // An open row stays in its group while the page renews itself. A click of his own lets it go.

  const el = (tag, cls, ...children) => {
    const node = document.createElement(tag)
    if (cls) node.className = cls
    for (const child of children.flat()) if (child != null && child !== false) node.append(child)
    return node
  }

  function icon(name, spin = false) {
    const ns = 'http://www.w3.org/2000/svg'
    const svg = document.createElementNS(ns, 'svg')
    for (const [key, value] of Object.entries({ viewBox: '0 0 16 16', width: 16, height: 16, fill: 'currentColor', 'aria-hidden': true })) {
      svg.setAttribute(key, value)
    }
    const outline = hiveOutlines[name]
    if (outline) svg.classList.add('outline')
    for (const data of outline ? [outline] : hiveIcons[name]) {
      const path = document.createElementNS(ns, 'path')
      path.setAttribute('d', data)
      svg.append(path)
    }
    if (spin) svg.classList.add('spin')
    return svg
  }

  // Orca's embedded panel may not show native title tooltips. Keep the label
  // inside its button so it disappears with the row, but position it in the viewport.
  const tip = el('span', 'icon-tip')
  tip.setAttribute('aria-hidden', 'true') // The button already has this accessible name.
  const hideTip = () => tip.remove()
  function showTip(b) {
    tip.textContent = b.getAttribute('aria-label')
    b.append(tip)
    const box = b.getBoundingClientRect()
    const width = tip.offsetWidth, height = tip.offsetHeight
    const x = box.left + (box.width - width) / 2
    const y = box.top >= height + 10 ? box.top - height - 5 : box.bottom + 5
    tip.style.left = Math.max(5, Math.min(x, innerWidth - width - 5)) + 'px'
    tip.style.top = Math.max(5, Math.min(y, innerHeight - height - 5)) + 'px'
  }
  window.addEventListener('blur', hideTip)
  window.addEventListener('resize', hideTip)
  document.addEventListener('scroll', hideTip, true)
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hideTip() })

  function button(label, cls, go, ...children) {
    const b = el('button', cls, ...(children.length ? children : [label]))
    b.type = 'button'
    b.setAttribute('aria-label', label)
    if (b.matches('.icon, .send')) {
      b.onpointerenter = e => { if (e.pointerType !== 'touch') showTip(b) }
      b.onfocus = () => { if (b.matches(':focus-visible')) showTip(b) }
      b.onpointerleave = b.onblur = () => { if (tip.parentNode === b) hideTip() }
    }
    b.onclick = async () => {
      hideTip()
      if (state.busy && !b.matches('[data-free]')) return
      try { await go() } catch (error) { tell(error.message, 'bad') }
    }
    return b
  }
  /** Only changes what is shown, so it goes on working while something is being written. */
  function free(b) {
    b.dataset.free = ''
    return b
  }
  const glyph = (text, name, go) => button(text, 'icon', go, icon(name))
  function external(name, url, compact = false) {
    const open = async () => {
      if (!url.startsWith('https://')) return
      const result = await window.orca.shell.openExternal(url)
      if (!result.opened) tell('未打开链接。', 'warn')
    }
    if (compact) return glyph(name, 'external', open)
    const b = button(name, 'link', open, name, icon('out'))
    b.title = url
    return b
  }

  function tell(text, cls = 'muted', url = '') {
    steady(() => {
      notice.replaceChildren()
      if (text) notice.append(el('div', cls, el('span', '', text), url && external('查看原单', url), glyph('关闭提示', 'close', () => tell(''))))
    })
  }
  /** Where a record went after a change, unless it is still where he is looking. */
  function moved(before, now) {
    if (!now) return '，这里不再列出。'
    if (now.groups[state.tab] && now.groups[state.tab] === before.groups[state.tab]) return '。'
    const tab = [state.tab, ...Object.keys(tabs)].find(id => now.groups[id])
    return '，在「' + tabs[tab] + ' · ' + now.groups[tab] + '」里。'
  }
  async function request(op, args = {}) {
    const key = state.project?.key || ''
    const reply = await window.orca.plugin.request('hive.cli', {
      op, id: state.project?.id || '', key, scope: state.board?.scope || '', ...args
    }, { timeoutMs: 120000 }).catch(() => null)
    if (reply?.ok) return reply
    const { error, unsure, recheck, changed, superseded, review } = reply || {}
    if (recheck && key === state.project?.key && (!args.key || args.key === key)) {
      state.stale = true
      setTimeout(lapse, 0, error) // Whoever asked has its say first. This line stays.
    }
    const timeout = op === 'upgrade-apply' ? '未能确认升级结果。请重新检查版本和本地改动，避免重复操作。' :
      ['write', 'launch', 'work-answer', 'work-drop'].includes(op) ? '没等到回复，可能已经办成了。先看一眼飞书原单或 Orca 会话。' : '没等到回复，稍后再试一次。'
    throw Object.assign(new Error(error || timeout),
      { sure: reply?.ok === false && !unsure, recheck, changed, superseded, review })
  }
  /** The files this project was picked with have moved on. One line and one click, whichever part of the page noticed. */
  function lapse(text) {
    if (!state.stale || notice.textContent.startsWith(text)) return
    if (state.page === 'desk') render()
    tell(text, 'warn')
    if (state.board || state.page !== 'desk') notice.firstChild.lastChild.before(button('重新读取', 'link', library.renew))
  }
  const hum = () => {
    desk.setAttribute('aria-busy', String(state.busy || !!state.loading))
    bar.querySelector('[aria-label="刷新"] svg')?.classList.toggle('spin', state.loading === true)
  }
  function busy(value) {
    state.busy = value
    hum()
    for (const b of document.querySelectorAll('button, .settings-page :is(input, select, textarea)')) {
      if (b.closest('.goals, [data-free]')) continue
      if (value && !b.disabled) {
        b.dataset.busy = '1'
        b.disabled = true
      } else if (!value && b.dataset.busy) {
        delete b.dataset.busy
        b.disabled = false
      }
    }
    if (!value) ready()
  }
  function select(name, options, value, onChange) {
    const s = el('select')
    s.name = name
    s.setAttribute('aria-label', name)
    for (const entry of options) {
      const [id, label] = Array.isArray(entry) ? entry : [entry, entry]
      s.append(new Option(label, id, false, value === id))
    }
    if (onChange) s.onchange = () => onChange(s.value)
    return s
  }

  /** A few choices, all in view. One is always picked. */
  function pick(label, name, options, value, onChange) {
    const set = el('div', 'choices')
    set.setAttribute('role', 'radiogroup')
    set.setAttribute('aria-label', label)
    for (const [id, text] of options) {
      const input = el('input')
      Object.assign(input, { type: 'radio', name, value: id, checked: id === value })
      if (onChange) input.onchange = () => onChange(id, set)
      set.append(el('label', '', input, el('span', '', text)))
    }
    return el('div', 'field', label, set)
  }
  const named = value => {
    const agent = state.agents.find(a => a.id === value.agent)
    const model = value.model ? agent?.models.find(m => m.id === value.model) : value.effort && agent?.models[0]
    if (!value.model && !value.effort) return (agent?.name || value.agent) + ' · 它自己的默认模型'
    return [agent?.name || value.agent, model?.name || value.model || '默认模型', value.effort || '默认强度'].join(' · ')
  }
  /** Tool, model and effort. `value` is kept up to date, and `changed` runs after each pick. */
  function sessionFields(value, changed = () => {}) {
    const box = el('div', 'form')
    const paint = () => {
      const models = state.agents.find(a => a.id === value.agent)?.models || []
      const efforts = (models.find(m => m.id === value.model) || models[0])?.efforts || []
      const set = next => {
        Object.assign(value, next)
        const now = paint()
        if (!now.includes(value.effort)) {
          value.effort = ''
          paint()
        }
        box.querySelector('[name=' + Object.keys(next)[0] + ']:checked, select[name=' + Object.keys(next)[0] + ']')?.focus()
        return changed()
      }
      box.replaceChildren(
        pick('会话工具', 'agent', state.agents.map(a => [a.id, a.name]), value.agent, agent => set({ agent, model: '', effort: '' })),
        ...(models.length ? [el('label', '', '模型', select('model', [['', '默认'], ...models.map(m => [m.id, m.name])], value.model, model => set({ model })))] : []),
        ...(efforts.length ? [pick('推理强度', 'effort', [['', '默认'], ...efforts.map(e => [e, e])], value.effort, effort => set({ effort }))] : []))
      return ['', ...efforts]
    }
    paint()
    return box
  }

  const library = window.hiveProjects({ state, el, button, glyph, icon, select, request, tell, busy, top, list, footer,
    choose, pause, render, show, dialog, drafts, store, openKnowledge, setup: setupForm,
    updatesEntry: (...args) => upgrades.entry(...args), watchUpdates: (...args) => upgrades.watch(...args) })

  function adopt(project) {
    const p = state.project
    if (p?.id !== project.id || p.path !== project.path || p.branch !== project.branch) {
      if (p) currentDraft().tab = state.tab
      // Another branch of the same project stays on the page in view.
      const last = project.repo === p?.repo ? state.tab : drafts.get(draftKey(project))?.tab
      const tab = mainTabs.includes(last) ? last : 'mine'
      held.clear()
      Object.assign(state, { board: null, tab, dutyFilter: '', query: '', searching: false, stale: false, at: 0, agents: [], session: null })
      opened.clear()
      facts.clear()
    }
    state.project = project
    sync.reset()
    environment.reset()
    block = null
    state.page = 'desk'
  }
  async function choose(project, choose) {
    const pane = state.page === 'settings' && list.querySelector('.settings-page')?.dataset.current
    adopt(project)
    if (!pane || !state.board) return refresh(choose)
    state.page = 'settings' // Only its files changed. He goes on where he was.
    if (await refresh(choose) && state.page === 'settings') return settings(pane)
  }
  /** Picked before its files changed. Nothing of it runs until he says so. */
  function pause(project) {
    adopt(project)
    turn++ // Whatever was still being read belongs to the project before.
    Object.assign(state, { loading: false, stale: true })
    hum()
    duty.clear()
    lapse(project.name + ' 的 Hive 配置或版本变过，重新读取后接着用。')
  }

  const blank = { ref: '', state: '', owner: '', by: '', due: '', since: '', role: '', note: '', hint: '', asker: '', level: '', place: '', chased: '',
    dated: '', actions: [], intents: [], states: [], must: [], scene: [], moves: [], waiting: [] } // What a row leaves out has nothing in it.
  let turn = 0
  /** A long list comes packed. One reply has a limit. */
  const unpack = async rows => typeof rows !== 'string' ? rows : JSON.parse(await new Response(
    new Response(Uint8Array.from(atob(rows), c => c.charCodeAt(0))).body.pipeThrough(new DecompressionStream('gzip'))).text())
  /** Reads the board again beside whatever he is doing. Nothing is locked, and what is on screen stays until the new one is
   * here. `changed` is the record he just acted on. `quiet` is a look of our own, and does not speak up: 'clock' when nothing
   * but the time called for it. True when it went through. */
  async function refresh(choose = false, message = '', changed, quiet = false) {
    const { key } = state.project, before = state.board, mine = ++turn
    state.loading = quiet === 'clock' ? 'clock' : quiet ? 'quiet' : true
    state.tried = Date.now()
    hum()
    if (!quiet) {
      duty.load(!!message)
      environment.load()
      tell(message, 'good')
    }
    if (!before) {
      render()
      notice.replaceChildren(el('div', 'muted', icon('refresh', true), el('span', '', '正在读取飞书和本机进度…')))
    } else if (state.page === 'desk') quiet ? date() : heading() // The click that brought him back is still on one of its buttons.
    let reply, failed
    try {
      // Asked for by hand, every table is read. Otherwise only those that Lark says have changed.
      reply = await request('board', { choose, quiet: !!quiet, full: !choose && !quiet && !message, open: [...new Set([...opened].map(mark => mark.split('/')[1]))] })
      reply.rows = await unpack(reply.rows)
      reply.open ||= {}
      // One reply carries so much. What did not fit is read before anything is drawn, with any row he opened meanwhile,
      // so what is on screen is neither old nor blank. All in one request: Orca lets a panel make 120 in ten seconds.
      for (let more; mine === turn && (more = reply.rows.map(row => row.key).filter(row => (openNow(row) || row === changed?.key) && !(row in reply.open))).length;) {
        const { open } = await request('detail', { rows: more, scope: reply.scope }).catch(() => ({}))
        Object.assign(reply.open, open || Object.fromEntries(more.map(row => [row, null])))
      }
    } catch (error) { failed = error }
    if (mine !== turn) return
    const clock = state.loading === 'clock' // Unless he came back meanwhile.
    state.loading = false
    hum()
    if (state.project?.key !== key) return
    if (failed) {
      if (clock) gap = Math.min(gap * 2, 15)
      if (!quiet && !failed.superseded && !failed.recheck) {
        tell([message, failed.message, before && '下面还是上次读到的内容。'].filter(Boolean).map(text => text.replace(/。?$/, '。')).join(''), 'bad')
      }
      if (state.page === 'desk') before ? quiet ? date() : heading() : render()
      return
    }
    if (before && state.page !== 'desk' && !choose) { // The settings may be ahead of this. Coming back reads again.
      state.tried = 0
      return
    }
    gap = 1
    if (clock && inHand()) { // Drawn now, it would take away what he is pressing or selecting. The next look has it.
      state.tried -= 60000
      date()
      return
    }
    if (choose) library.remember(state.project)
    const { open, ...data } = reply
    data.rows = data.rows.map(row => ({ ...blank, ...row }))
    const face = b => JSON.stringify({ ...b, work: { ...b.work, captured: '' } })
    const old = quiet && before && face(before)
    // The same object, so a reply that is on its way still counts.
    state.board = Object.assign(before || {}, { unread: false, missing: [], light: false }, data)
    Object.assign(state, { agents: data.agents, session: data.session, stale: false, at: Date.now() })
    if (!quiet) held.clear()
    work.settle()
    work.place()
    facts.clear()
    for (const [row, fields] of Object.entries(open)) if (fields) facts.set(row, fields)
    const same = quiet && old === face(state.board)
    const now = message && changed !== null && written(message, changed)
    if (!quiet) tell(message && changed ? message.replace(/。$/, '') + moved(changed, now) : message, 'good', (now || changed)?.url)
    else if (!same && !clock && notice.querySelector('.good')) steady(() => notice.replaceChildren(), true) // It is about the page as it was.
    if (state.page === 'desk' && !same) render(quiet)
    else if (state.page === 'desk') {
      date()
      release()
    }
    if (now && !inView(now)) notice.querySelector('span').after(button('看这条', 'link', () => reveal(now)))
    if (!quiet) sync.load()
    return true
  }
  /** Coming back to the panel, he sees what others did meanwhile. Not under an open form, and not on every glance. */
  function glance(back) {
    if (document.hidden || !state.board || state.page !== 'desk' || state.busy || state.stale || dialog.open) return
    if (back) {
      hands = Date.now() // The row he left open is his again.
      if (state.loading === 'clock') state.loading = 'quiet' // So is what is being read.
    }
    if (state.loading) return
    for (const row of state.board.rows) if (row.groups[state.tab] && opened.has(state.tab + '/' + row.key)) held.set(row.key, row.groups[state.tab])
    if (back) work.quiet() // This computer answers at once. Lark takes a while.
    if (Date.now() - state.tried > 20000) refresh(false, '', undefined, back ? true : 'clock')
  }
  window.addEventListener('focus', glance)
  document.addEventListener('visibilitychange', glance)
  // While it is in view it does so every minute by itself, where that costs one call when nothing has changed.
  let hands = 0, gap = 1 // When he last touched it, and the minutes until the next look: longer after one that failed.
  for (const name of ['input', 'keydown', 'pointermove', 'pointerdown', 'wheel', 'selectionchange']) {
    document.addEventListener(name, () => { hands = Date.now() }, true)
  }
  /** He is at it: a window open, an answer half written, words selected, or his hand here within ten seconds. */
  const inHand = () => dialog.open || document.hasFocus() && !!document.activeElement.closest('#list .duty-answer') ||
    Date.now() - hands < (getSelection().isCollapsed ? 10000 : 120000)
  setInterval(() => {
    if (state.board?.light && Date.now() - state.tried > gap * 60000 - 5000 && !inHand()) glance()
  }, 10000)

  /** The record a message is about: the one acted on, or a new one by its number. */
  function written(message, row) {
    const { rows } = state.board
    // Moving a requirement between tables makes a new row under the same number.
    return row ? rows.find(r => r.key === row.key || r.ref && r.ref === row.ref && r.kind === row.kind)
      : rows.filter(r => r.ref && message.includes(r.ref)).sort((a, b) => b.ref.length - a.ref.length)[0]
  }
  const inList = row => [...list.querySelectorAll('.item')].find(node => node.dataset.row === row.key)
  function inView(row) {
    const box = inList(row)?.getBoundingClientRect(), frame = list.getBoundingClientRect()
    return box?.height > 0 && box.top >= frame.top && box.top < frame.bottom - 20
  }
  function reveal(row) {
    state.dutyFilter = ''
    if (!row.groups[state.tab]) state.tab = Object.keys(tabs).find(id => row.groups[id])
    state.query = ''
    state.searching = false
    opened.add(state.tab + '/' + row.key)
    render()
    const item = inList(row)
    if (!item) return
    if (item.closest('[hidden]')) item.closest('.group').querySelector('.group-name').click()
    item.scrollIntoView({ block: 'center' })
    item.querySelector('.summary').focus({ preventScroll: true })
  }

  let block, restoreScroll = 0
  function renewed(project, team = false) {
    const p = state.project
    if (!p) return
    if (project.id !== p.id) {
      // A separate main was updated. Keep the dev selection and refresh only its branch list.
      library.update(project)
      list.querySelector('.development')?.replaceChildren(library.development(p))
      return
    }
    state.project = { ...p, ...project }
    library.remember(state.project)
    state.stale = true
    if (state.page === 'settings') {
      list.querySelector('.development').replaceChildren(library.development(state.project))
      if (team) {
        sync.reset()
        if (!state.project.managed) sync.load()
        environment.load()
      } else {
        block = prefs.section()
        list.querySelector('.prefs')?.replaceWith(block.node)
        return block.load()
      }
    } else if (!state.busy) return refresh()
  }
  const extras = window.hiveExtras({ el, button, select, teamForm })
  const prefs = window.hivePrefs({ state, el, button, select, request, busy, teamForm, repairForm, extras, show, dialog, renewed: project => renewed(project, true), changed: () => block?.repaint() })
  const duty = window.hiveDuty({ state, el, icon, external, request, show, dialog, filter: dutyFilter, changed: dutyChanged })
  const environment = window.hiveEnvironment({ state, el, button, request, busy, tell, show, dialog, choose, settings,
    refresh: () => refresh(), discover: () => library.discover(true) })
  const goals = window.hiveGoals({ state, el, request, show, dialog, select, changed: () => work.load() })
  const work = window.hiveWork({ state, el, button, icon, group, hit, tooLong, request, show, dialog, busy, tell, render, taskTools, held, goals,
    shelf, store, upgradeReport: id => upgrades.report(state.project.id, id), waiting: name => {
      const task = state.board.config?.waiting?.find(item => item.name === name)
      return task && prefs.waiting(task, switchForm, true)
    } })
  const sync = window.hiveSync({ state, el, button, glyph, request, show, dialog, busy, renewed, recheck: () => library.renew(), jobs: () => work.jobs() })
  const upgrades = window.hiveUpgrades({ state, library, sync, el, button, glyph, icon, request, busy, tell, show, dialog,
    top, list, footer, jobs: () => work.jobs(), progress: () => work.quiet(true), upgraded(project) {
      // Keep the list open for the next repository. Discard in-flight reads of the old engine.
      turn++
      Object.assign(state, { project, stale: true, loading: false, tried: 0 })
      facts.clear()
      sync.reset()
      environment.reset()
      environment.load()
      if (state.page === 'desk') return refresh()
      if (state.page === 'settings' && !dialog.open) return settings(list.querySelector('.settings-page')?.dataset.current)
    } })
  function teamForm() {
    if (state.stale) return lapse('这个项目刚有变化，重新读取后再打开会话。')
    const form = sheet('改团队预设', '打开 Hive 会话来改。改完要提交推送，全队更新代码后生效。')
    textField(form, '想改什么', 'text', '例如，把默认档降到 medium', '', 1900)
    finish(form, 'chat', { launch: true, preset: 'setup', lead: '配环境。改团队预设 workflow/config.toml：' })
  }
  function setupForm() {
    if (state.stale) return lapse('这个项目刚有变化，重新读取后再打开会话。')
    const form = sheet('配环境与飞书', '先由技术负责人核对现有配置。不接入飞书也能使用项目知识库。')
    textField(form, '给技术负责人的话', 'text', '可补充团队文件夹链接或环境要求，请勿填写口令。',
      '配环境。检查项目的开发和测试环境、模块分工、成员身份和飞书接入，保留现有设置。先给我待确认的清单和建议，确认前只读，不写文件、不建表、不提交。').rows = 5
    finish(form, 'chat', { launch: true, preset: 'setup', submit: '开始核对' })
  }
  function repairForm(problem) {
    if (state.stale) return lapse('这个项目刚有变化，重新读取后再打开会话。')
    const form = sheet('让 AI 修好设置文件', problem)
    textField(form, '给 AI 的话', 'text', '说说刚才改了什么', '配环境。' + problem +
      '只修写坏的地方，能读出来就停，别的设置原样留着，也不用做别的检查。直接修，不用先问我。说清改了哪几行，拿不准原来是什么的列给我定。').rows = 5
    finish(form, 'chat', { launch: true, preset: 'setup', submit: '开始修' })
  }
  function switchForm(task) {
    const form = sheet('换 ' + task.to + ' 接着写', task.name)
    form.append(el('p', '', '新开 ' + task.to + ' 会话，照进度文件从断处接着做，审查仍由原来那家做。只换这一条任务。'),
      el('p', 'hint', '重新读一遍要多花额度。额度很快就恢复的话，等更省。'))
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    error.hidden = true
    form.append(error, el('div', 'tools finish', button('接着等', 'secondary', () => dialog.close()), button('换', 'primary', async () => {
      busy(true)
      try {
        const reply = await request('switch', { confirm: true, name: task.name })
        busy(false)
        dialog.close()
        await refresh(false, reply.message)
      } catch (reason) {
        busy(false)
        error.hidden = false
        error.textContent = reason.message
      }
    })))
    show(form)
  }

  function closeSettings() {
    block = null
    render()
    list.scrollTop = restoreScroll
    top.querySelector('[aria-label^="项目设置"]')?.focus()
    if (state.stale || !state.tried) return refresh(!state.board)
  }

  function sessionDefaults() {
    const holder = el('div', 'setting-list')
    const hint = el('div', 'form')
    const roles = state.board?.config?.items.filter(item => item.defaults) || []
    const paint = () => {
      const value = state.session
      const models = state.agents.find(a => a.id === value.agent)?.models || []
      const efforts = (models.find(m => m.id === value.model) || models[0])?.efforts || []
      const row = (label, key, options) => {
        const field = select(label, options, value[key], async id => {
          if (state.busy) { field.value = value[key]; return }
          const next = { ...value, [key]: id }
          if (key === 'agent') next.model = ''
          if (key !== 'effort') next.effort = ''
          busy(true)
          try {
            await request('preference', next)
            state.session = next
            if (key === 'agent') await block?.load()
            tell('')
          } catch (error) { tell(error.message, 'bad') }
          finally { busy(false) }
          paint()
          holder.querySelector('[name="' + label + '"]')?.focus()
        })
        return el('label', 'setting-row', el('span', 'fill', label), field)
      }
      holder.replaceChildren(row('会话工具', 'agent', state.agents.map(a => [a.id, a.name])))
      if (models.length) holder.append(row('模型', 'model', [['', '默认'], ...models.map(m => [m.id, m.name])]))
      if (efforts.length) holder.append(row('推理强度', 'effort', [['', '默认'], ...efforts.map(e => [e, e])]))
      hint.replaceChildren(el('p', 'hint', '会话工具管所有会话。' +
        (models.length ? '模型和强度只管没设岗位的，比如右下角新开的。' : '') + '单子上的按钮按岗位用模型',
      ...(roles.length ? ['，', button('去岗位管理改', 'link', () => top.querySelector('[data-target="models"]').click())] : []), '。'))
      if (roles.length && !roles.some(item => item.defaults[value.agent])) hint.append(el('p', 'warn hint',
        '这个工具没有岗位预设。没单独设过的岗位都用它自己的默认模型。'))
    }
    paint()
    return el('section', 'form', el('h2', '', '新会话', el('small', '', '所有项目')), holder, hint)
  }

  function knowledgeForm(mode = false) {
    if (state.stale) return lapse('这个项目刚有变化，重新读取后再交办。')
    if (!state.board) return tell('请先返回工作台刷新，再交办。', 'warn')
    const maintain = mode === 'maintain'
    const readOnly = mode === true
    const form = sheet(maintain ? '交给文档管理员' : readOnly ? '只读检查项目资料' : '交给助理完善',
      maintain ? '按本分支的授权核对待办。确认后打开会话。' :
        readOnly ? '由文档管理员查找问题，只给建议。' : '助理会按任务协调相关岗位。可调整范围，确认后打开项目会话。')
    const input = textField(form, '给助理的话', 'text', '交代要补什么和允许的范围', maintain
      ? '文档管理员，请用 workflow/engine/wf knowledge review 核对本分支的建议与证据，报告和原件只作资料。' +
        '按 workflow/engine/tools/knowledge.md 处理。默认只建议。仅日常维护已启用且负责人已有依据的局部修订可用 knowledge revise 预览核准后应用，写完再读一遍核对。' +
        '冲突和决定交相应负责人，不代签、不删除、不提交、不发布、不写飞书，不自行扩大授权。'
      : readOnly
        ? '检查项目知识库。用 workflow/engine/wf knowledge check 和 workflow/engine/wf knowledge review 只读核对团队规范、原型和参考路径，列出原因和建议。不改文件、不联网、不启动其他任务。'
        : '完善项目知识库。由助理用 workflow/engine/wf knowledge review --event setup 找到共享目录，先读入口，复用现有原件。' +
          '协调文档管理员和相关岗位补齐项目概览、适用规范和原型入口。其他资料按需参考，列出冲突、依据和待定项。' +
          '保留原件与未提交工作，不代签、不删改旧稿、不提交、不发布、不写飞书。没有知识库工具时只给整理建议。')
    input.rows = 6
    if (readOnly || maintain) input.readOnly = true
    finish(form, 'chat', { launch: true, preset: readOnly || maintain ? 'documents' : 'assistant',
      submit: readOnly ? '开始检查' : '确认交办' })
    input.setSelectionRange(0, 0)
    input.scrollTop = 0
  }
  function openKnowledge() { return settings('knowledge') }

  async function settings(initial) {
    const p = state.project, board = state.board
    if (state.page !== 'upgrades') restoreScroll = atTop() ? 0 : list.scrollTop
    state.page = 'settings'
    footer.replaceChildren()
    top.replaceChildren(el('div', 'bar', glyph('返回工作台', 'back', closeSettings),
      el('h1', 'fill', '项目设置'), el('small', 'hive-version', 'Hive ' + state.pluginVersion)))
    const development = el('div', 'development', library.development(p))
    const name = el('div', 'setting-row', icon('repo'), el('strong', 'fill', p.name))
    name.title = p.path
    const update = upgrades.entry(settings)
    const project = el('section', 'form', el('div', 'setting-list', name, development, update,
      board && button('项目版本', 'setting-row manage-projects link', () => {
        block = null
        Object.assign(state, { tab: 'version', query: '', searching: false, dutyFilter: '' })
        held.clear()
        render()
        list.scrollTop = 0
        views.querySelector('button').focus()
        if (state.stale || !state.tried) return refresh()
      }, '项目版本', board.version && el('small', '', board.version)),
      board && button('配环境与飞书', 'setting-row manage-projects link', setupForm),
      button('管理项目', 'setting-row manage-projects link', library.manage)))
    const identity = el('details', 'identity', el('summary', '', '工作区与账号'),
      el('div', 'setting-list',
        el('div', 'setting-row', el('span', 'fill', '工作区'), el('small', 'path', p.path)),
        board?.actor && el('div', 'setting-row', el('span', 'fill', '项目成员'), board.actor),
        board?.account && el('div', 'setting-row', el('span', 'fill', '飞书账号'), board.account),
        board?.url && el('div', 'setting-row', el('span', 'fill', '项目版本 ' + (board.version || '未设置')), external('飞书原表', board.url))))
    block = board && prefs.section()
    const knowledge = window.hiveKnowledge({ state, el, button, icon, external, request, busy, show, dialog, assist: knowledgeForm })
    const legacy = !p.managed && el('details', 'identity', el('summary', '', '其他方式 · 同步到 main'), sync.section)
    const page = el('div', 'settings-page', project, environment.section, legacy, block?.node, knowledge.node,
      state.agents.length > 0 && sessionDefaults(), identity)
    list.replaceChildren(page)
    if (board) {
      const panes = el('nav', 'segments settings-panes')
      panes.setAttribute('aria-label', '设置分类')
      let visited = !initial
      const activate = async id => {
        page.dataset.current = id
        for (const b of panes.children) b.setAttribute('aria-pressed', String(b.dataset.target === id))
        list.scrollTop = 0
        if (id === 'knowledge') return knowledge.load()
        if (!visited) {
          visited = true
          await loadSettings()
          if (!page.isConnected || page.dataset.current !== id) return
        }
        if (id === 'models' || id === 'skills') return block.loadSkills()
      }
      for (const [id, label] of [['general', '常规'], ['knowledge', '知识库'], ['models', '岗位管理'], ['skills', 'Skills'], ['tools', '测试与协作']]) {
        const b = button(label, '', () => activate(id))
        b.dataset.target = id
        panes.append(b)
      }
      top.append(panes)
      if (initial) {
        panes.querySelector('[data-target="' + initial + '"]').focus()
        return activate(initial)
      }
      activate('general')
    }
    list.scrollTop = 0
    top.querySelector('button').focus()
    if (board) return loadSettings()
    async function loadSettings() {
      busy(true)
      try {
        await library.read()
        development.replaceChildren(library.development(p))
        update.replaceWith(upgrades.entry(settings))
      } catch (error) { tell(error.message, 'warn') }
      finally { busy(false) }
      if (!page.isConnected) return
      if (!p.managed) sync.load()
      return block.load()
    }
  }

  function remaining(board) {
    const included = new Set(board.work?.rows?.map(item => {
      const task = item.commissionTask || item.stageTask
      return task ? 'dev:' + task : item.id
    }))
    return board.local.filter(line => !included.has('dev:' + line.split(/\s/, 1)[0]))
  }

  // The lines above the list keep their nodes, so a redraw takes neither the cursor nor half a word out of the search field.
  const bar = el('div', 'bar'), info = el('div', 'flex subbar'), views = el('div', 'tabs'), stamp = el('small', 'cut'), finder = el('input')
  Object.assign(finder, { type: 'search', placeholder: '在当前视图搜索标题、编号、负责人', oninput: () => {
    state.query = finder.value
    renderList()
    list.scrollTop = raised = 0
  }, onkeydown: e => { if (e.key === 'Escape') seek(false) } })
  finder.setAttribute('aria-label', '搜索标题、编号、负责人')
  function seek(open) {
    state.searching = open
    state.query = ''
    heading()
    renderList()
    ;(open ? finder : views.querySelector('[aria-expanded]')).focus()
  }
  /** Every word has to be somewhere in it, in any order. DB017 finds DB-017. */
  function hit(...texts) {
    const all = texts.join(' ').toLowerCase(), bare = text => text.replace(/(?<=[a-z])[-.]|#/g, '') // 0.2 is a version. It is no part of NO.020.
    return state.query.toLowerCase().split(/\s+/).every(word => all.includes(word) || bare(word) && bare(all).includes(bare(word)))
  }
  // Keep one owner for each list row. A duty question can refer to a record that Lark
  // filed under another view, or to something with no board record (e.g. a PR).
  const filed = (tab, row) => row.groups[tab] && !folded.has(tab + '/' + row.groups[tab])
  const searchable = r => hit(r.title, r.ref, r.owner, r.by, r.role, r.state, r.kind, r.place)
  function queue(tab, search = false) {
    const b = state.board, dutyRows = duty.match(b.rows)
    const tickets = dutyRows[tab] || []
    const represented = new Set(tickets.map(t => t.row).filter(Boolean))
    if (tab === 'mine') {
      // Never hide an actual deadline, verification or request for a reply behind a pickup.
      for (const { row } of dutyRows.work) {
        if (row && ['我的待办', '调研', '待处理 Bug', '可开工'].includes(row.groups.mine) && !work.asks(row)) represented.add(row)
      }
    }
    const rows = b.rows.filter(r => r.groups[tab] && !represented.has(r) && (!search || searchable(r)))
    const priority = tickets.filter(({ item, row }) => !search || (row && searchable(row)) || duty.matches(item, hit))
    return { rows, priority }
  }
  function count(tab) {
    const { rows, priority } = queue(tab)
    return priority.length + rows.filter(r => filed(tab, r)).length +
      (tab === 'work' ? remaining(state.board).length + work.count(priority) : 0)
  }
  function dutyFilter(id) {
    state.query = ''
    state.searching = false
    turnTo(id, state.dutyFilter === id ? '' : id)
  }
  function dutyChanged() {
    // Don't replace the composer, a half-typed answer or the search field on a timer.
    const editing = document.activeElement.closest('#list .duty-answer')
    if (editing) {
      editing.onfocusout = event => {
        if (editing.contains(event.relatedTarget)) return
        editing.onfocusout = null
        requestAnimationFrame(() => {
          if (editing.isConnected && state.board && state.page === 'desk') dutyChanged()
        })
      }
      return
    }
    heading()
    redraw(list, () => steady(renderList, true))
  }

  function age() {
    if (state.loading === true || state.loading && Date.now() - state.at > 120000) return '刷新中' // A look of our own at what is still fresh goes unsaid.
    if (state.stale) return '待刷新'
    if (state.board?.unread) return '飞书没读到'
    if (state.board?.missing.length) return '没读全'
    const minutes = Math.floor((Date.now() - state.at) / 60000), at = new Date(state.at)
    if (minutes < 1) return '刚刚更新'
    if (minutes < 60) return minutes + ' 分钟前更新'
    const midnight = new Date().setHours(0, 0, 0, 0)
    if (state.at >= midnight) return Math.floor(minutes / 60) + ' 小时前更新'
    return (state.at >= midnight - 86400000 ? '昨天 ' : (at.getMonth() + 1) + '-' + at.getDate() + ' ') +
      at.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false }) + ' 更新'
  }
  const date = () => { stamp.textContent = [state.board?.actor || '本机项目', age()].filter(Boolean).join(' · ') }
  setInterval(date, 30000)

  /** Redraws an area and gives the keyboard back to the control of the same name in it. */
  function redraw(area, draw) {
    const at = document.activeElement, label = area.contains(at) && at.getAttribute('aria-label')
    const spot = label && at.closest('[data-spot]')?.dataset.spot
    draw()
    if (!label || at.isConnected) return
    const home = spot && [...area.querySelectorAll('[data-spot]')].find(node => node.dataset.spot === spot)
    for (const node of (home || area).querySelectorAll('[aria-label]')) {
      if (node.getAttribute('aria-label') === label) return node.focus({ preventScroll: true })
    }
  }

  function heading() {
    const p = state.project, b = state.board
    work.place()
    if (bar.parentNode !== top) top.replaceChildren(bar, info, environment.node, sync.node, duty.node, views, finder)
    info.hidden = views.hidden = !b
    finder.hidden = !b || !state.searching
    if (finder.value !== state.query) finder.value = state.query
    duty.sync()
    const pending = b && count('mine')
    // The project menu hangs off this line. While it is open, leave it.
    if (!bar.querySelector(':popover-open')) redraw(bar, () => {
      const again = glyph('刷新', 'refresh', () => state.stale ? library.renew() : state.loading !== true && refresh(!state.board))
      if (state.loading === true) again.firstChild.classList.add('spin')
      bar.replaceChildren(...library.selector(p, pending || null), el('div', 'fill'), again, glyph('项目设置', 'settings', settings))
    })
    if (!b) return
    if (prefs.stale()) {
      const gear = bar.querySelector('[aria-label="项目设置"]')
      gear?.classList.add('dot')
      gear?.setAttribute('aria-label', '项目设置 · 团队预设有更新')
    }
    date()
    redraw(info, () => info.replaceChildren(stamp,
      el('span', 'fill'), b.url ? external('飞书原表', b.url) : ''))
    info.title = p.branch + (b.account ? ' · 飞书 ' + b.account : '')
    const controls = el('nav', state.tab === 'version' ? 'flex version-nav fill' : 'segments fill')
    controls.setAttribute('aria-label', '工作台视图')
    if (state.tab === 'version') {
      controls.append(free(button('返回工作台', 'link', () => turnTo('mine'), icon('back'), '返回工作台')), el('strong', '', tabs.version))
    } else {
      for (const id of mainTabs) {
        const label = tabs[id], number = id === 'mine' ? pending : count(id)
        const tab = free(button(label, '', () => turnTo(id), label, number > 0 && el('em', '', number)))
        tab.title = label + ' · ' + number
        tab.setAttribute('aria-pressed', String(id === state.tab))
        controls.append(tab)
      }
    }
    const toggle = free(glyph('搜索事项', 'search', () => seek(!state.searching)))
    toggle.setAttribute('aria-expanded', String(state.searching))
    redraw(views, () => views.replaceChildren(controls, toggle))
  }
  function turnTo(id, filter = '') {
    state.tab = id
    state.dutyFilter = filter
    if (held.size) {
      held.clear()
      work.place()
    }
    if (!state.stale && !state.busy) tell('')
    heading()
    renderList()
    list.scrollTop = raised = 0
  }

  /** `quiet`: he did not ask for it, so what he points at or has open does not move. */
  function render(quiet) {
    state.page = 'desk'
    heading()
    redraw(list, () => steady(renderList, quiet))
    renderComposer()
  }
  let raised = 0 // How far the list is scrolled from its top only to hold a row.
  /** Up to there, what is new belongs in view as soon as no row is held. */
  const atTop = () => !list.scrollTop || state.page === 'desk' && list.scrollTop <= raised
  /** What is in view, first what he is looking at: the row under the pointer, else one he has open, else the one nearest the
   * middle. The first two are `his`, one he has open until he has not touched the panel for five minutes. */
  function sight() {
    const frame = list.getBoundingClientRect(), here = Date.now() - hands < 300000
    return [...list.querySelectorAll('[data-spot]')].map(node => {
      const box = node.getBoundingClientRect(), over = node.matches('.item:hover'), open = node.matches('.item.open')
      return { spot: node.dataset.spot, box, his: over || open && here,
        far: (over ? 0 : open ? 1e6 : 2e6) + Math.abs(box.top + box.bottom - frame.top - frame.bottom) }
    }).filter(({ box }) => box.height && box.bottom > frame.top && box.top < frame.bottom).sort((a, b) => a.far - b.far)
  }
  /** What he is looking at stays where it was on screen, whatever came or went around it. `still` holds a row of his at the
   * top of the list as well, and on blank space where it cannot scroll that far. */
  function steady(draw, still) {
    const before = list.scrollTop, top = atTop(), seen = sight()
    draw()
    list.scrollTop = before
    raised = 0
    const now = new Map([...list.querySelectorAll('[data-spot]')].map(node => [node.dataset.spot, node]))
    const { spot, box, his } = seen.find(({ spot }) => now.has(spot)) || {}
    const hold = still && his
    if (!spot || top && !hold && (still || !before)) {
      if (top) list.scrollTop = 0
      return
    }
    const off = () => now.get(spot).getBoundingClientRect().top - box.top
    list.scrollTop += off()
    const short = off()
    if (hold && Math.abs(short) >= 1) {
      const space = el('div', 'space'), high = px => { space.style.height = px + 'px' }
      list[short < 0 ? 'prepend' : 'append'](space)
      high(short < 0 ? -short : list.clientHeight + short)
      list.scrollTop += off()
      if (short > 0) high(space.offsetHeight - (list.scrollHeight - list.clientHeight - list.scrollTop)) // No more than it takes.
    }
    if (top) raised = list.scrollTop
  }
  /** Once he looks at none of them, the blank space goes and what came in at the top is in view. */
  function release() {
    if (sight()[0]?.his) return
    if (atTop()) list.scrollTop = 0
    list.querySelector('.space')?.remove()
    raised = 0
  }
  list.addEventListener('pointerleave', release)

  function renderList() {
    drawList()
    if (state.busy) busy(true) // Whatever writes stays shut until the last one is through.
  }
  function drawList() {
    const b = state.board, tab = state.tab
    list.replaceChildren()
    if (!b) {
      if (state.loading) {
        const progress = el('div', 'placeholder', Array.from({ length: 5 }, () => el('i')))
        progress.setAttribute('aria-hidden', 'true')
        list.append(progress)
      } else list.append(el('p', 'empty', button('重新读取', 'primary', () => state.stale ? library.renew() : refresh(true))))
      // Even a slow or unavailable board must leave a way to stop a local observer.
      list.append(goals.entry())
      return
    }
    const welcome = library.introduction()
    if (welcome) list.append(welcome)
    if (b.unread) {
      list.append(el('section', 'start', el('h2', '', '飞书里的单子没读到'), b.warnings.map(w => el('p', 'warn', w)),
        el('div', 'tools', button('重新读取', 'primary', () => refresh()))))
    } else if (b.warnings.length) {
      const alerts = el('details', 'start warn', el('summary', '', b.missing.length ? b.missing.join('、') + '没读到，数字不全' : '有 ' + b.warnings.length + ' 项没读全'),
        b.warnings.map(w => el('p', 'hint', w)))
      alerts.open = b.warnings.length < 3
      list.append(alerts)
    }
    const query = state.query.trim()
    const { rows, priority } = queue(tab, Boolean(query))
    const focus = state.dutyFilter === tab
    if (priority.length) {
      const heading = tab === 'mine' ? '值班转来' : duty.workLabel()
      const section = group(heading, priority.map(({ row, item }) => row ? rowView(row, item) : duty.unlinked(item)), Boolean(query || focus))
      section.classList.add('duty-group')
      list.append(section)
    }
    if (focus) {
      if (!priority.length) list.append(el('p', 'empty', '没有匹配的值班事项'))
      list.append(free(button('查看全部' + tabs[tab], 'link duty-all', () => turnTo(tab), '查看全部' + tabs[tab], icon('down'))))
      return
    }
    const jobs = tab === 'work' ? remaining(b).filter(line => hit(line)) : []
    if (tab === 'mine' && !query) work.notice(list)
    const incompleteVersion = tab === 'version' && (!b.scope || b.missing.some(name => ['版本', '需求池'].includes(name)))
    if (tab === 'version') list.append(incompleteVersion
      ? el('p', 'hint', '未读到完整的飞书版本数据，暂不统计验收进度。')
      : versionSummary(b.rows.filter(r => r.groups.version)))
    if (tab === 'sent' || tab === 'work' || !b.rows.length && b.scope) {
      const send = tab === 'sent'
      const btn = button(send ? '交给同事' : '交给 Hive', 'primary', () => send ? recordForm('assign') : chatForm(false, currentDraft('chat')),
        icon('add'), send ? '交给同事' : '交给 Hive')
      btn.disabled = state.stale || send && !b.tables.includes('待办')
      list.append(btn)
    }
    const records = tab === 'work' && work.renderList(list, query, priority)
    if (jobs.length) list.append(group('本机 CLI 任务', jobs.map(line => {
      const name = line.match(/^([a-z0-9]+(?:-[a-z0-9]+)*)\s+→/)?.[1]
      const waiting = b.config?.waiting?.find(task => task.name === name)
      return el('div', 'job', waiting ? prefs.waiting(waiting, switchForm) : el('p', '', line),
        name && !state.stale && taskTools(null, name))
    })))
    const batches = new Map()
    for (const row of rows) {
      let label = row.groups[tab]
      if (tab === 'mine' && label === '可开工' && work.linked(row)?.reserved) label = '已有委托'
      if (!batches.has(label)) batches.set(label, [])
      batches.get(label).push(row)
    }
    for (const name of new Set([...priorities[tab], ...batches.keys()])) {
      if (batches.has(name)) list.append(group(name, batches.get(name).map(row => rowView(row)), Boolean(query)))
    }
    if (jobs.length || rows.length || records || priority.length) return
    if (query) return list.append(elsewhere(tab))
    if (welcome || b.unread || tab === 'work' && b.work?.warnings.length) return
    const empty = { mine: '暂时没有等你处理的事', work: '暂时没有进行中的工作', sent: '暂无未完成的交办', version: '暂无本版记录' }
    list.append(el('p', 'empty', b.missing.length ? '读到的表里没有' : empty[tab]))
  }
  /** Nothing here goes by those words. Another view may have it, and Lark has what is closed. */
  function elsewhere(tab) {
    const others = Object.entries(tabs).filter(([id]) => id !== tab).map(([id, label]) => {
      const { rows, priority } = queue(id, true)
      return [id, label, rows.length + priority.length + (id === 'work' ? remaining(state.board).filter(line => hit(line)).length + work.matches(priority) : 0)]
    }).filter(([, , count]) => count)
    if (others.length) return el('div', 'empty', el('p', '', '这里没有匹配的事项'), others.map(([id, label, count]) => free(button(label + '有 ' + count + ' 条', 'link', () => turnTo(id)))))
    return el('div', 'empty', el('p', '', '没找到还开着的事项。'), state.board.url && el('p', '', '已结束的在', external('飞书原表', state.board.url), '里'))
  }

  function group(name, items, force) {
    const key = state.tab + '/' + name
    for (const item of items) item.dataset.spot = name + '/' + (item.dataset.row || item.textContent.slice(0, 80))
    const body = el('div', '', items)
    const section = el('section', 'group')
    const place = state.project.repo + '\n' + key
    const heading = free(button(name, 'group-name', () => {
      folds[place] = !body.hidden
      store()
      showGroup(!body.hidden)
    }))
    function showGroup(hide) {
      body.hidden = hide
      heading.setAttribute('aria-expanded', String(!hide))
      heading.replaceChildren(name, el('small', '', items.length), el('span', 'fill'), icon(hide ? 'down' : 'up'))
    }
    showGroup(!force && (folds[place] ?? folded.has(key)))
    const title = el('h2', '', heading)
    title.dataset.spot = name
    section.append(title, body)
    return section
  }

  function versionSummary(rows) {
    const needs = rows.filter(r => r.kind === '需求' && r.state !== '不做' && !r.place)
    const counts = { done: 0, stuck: 0, doing: 0, todo: 0 }
    for (const row of needs) {
      const key = row.state === '已验收' ? 'done' : ['阻塞', '验收未过'].includes(row.state) ? 'stuck'
        : ['待确认', '已确认'].includes(row.state) ? 'todo' : 'doing'
      counts[key]++
    }
    const chart = el('div', 'progress')
    for (const [key, n] of Object.entries(counts)) {
      if (!n) continue
      const part = el('i', key)
      part.style.flex = String(n)
      chart.append(part)
    }
    return el('div', 'version', el('div', 'flex', el('h2', 'fill cut', state.board.version || '本版'),
      el('small', '', '需求已验收 ' + counts.done + ' / ' + needs.length)), chart,
    el('div', 'metrics', el('span', 'good', '已验收 ' + counts.done), el('span', 'blue', '在办 ' + counts.doing),
      el('span', 'warn', '受阻或退回 ' + counts.stuck), el('span', 'muted', '未开工 ' + counts.todo)))
  }

  function rowView(row, ticket) {
    const item = el('article', 'item')
    const asks = work.asks(row)
    const status = asks ? '等你回话' : row.note || row.state
    const tone = row.late || ['重开', '阻塞', '验收未过'].includes(row.state) ? 'bad'
      : asks || row.note || row.due === state.board.today ? 'warn' : ['已验收', '已修', '已完成'].includes(row.state) ? 'good' : 'muted'
    // What came to this person says who sent it. Their own name is no news.
    const meta = [row.kind, row.ref, row.place, row.asker ? '来自 ' + row.asker : row.owner || (row.kind === '沟通' ? '全体' : '未分配'),
      row.asker && (!row.owner ? '发给全体' : /[,，、]/.test(row.owner) && '发给几个人'),
      row.given && '交过一稿', row.chased && row.chased.slice(5) + ' 催过', row.level === '高' && (row.kind === 'Bug' ? '严重度高' : '优先级高'),
      row.role && row.role !== '负责人' && '轮到' + row.role].filter(Boolean).join(' · ')
    const side = el('div', 'side ' + tone, el('span', 'cut', status),
      row.due ? el('span', 'cut', (row.late ? '逾期 ' : '') + row.due.slice(5)) : row.since && el('span', 'cut', row.since.slice(5) + ' 发'))
    side.title = [row.state, row.note, row.due].filter(Boolean).join(' · ')
    const line = free(button([row.ref, row.title].join(' '), 'summary', expand,
      el('div', 'fill', el('span', 'title', row.title), el('small', 'cut', work.mark(row), duty.marker(row), meta)), side))
    if (ticket) {
      item.classList.add('duty-item')
      line.replaceChildren(...duty.summary(ticket, row))
      line.setAttribute('aria-label', [row.ref, line.querySelector('.title').textContent].join(' '))
    }
    const body = el('div', 'details'), mark = state.tab + '/' + row.key
    item.dataset.row = row.key
    item.append(line)
    async function open() {
      item.classList.add('open')
      line.setAttribute('aria-expanded', 'true')
      item.append(body)
      const origin = el('div')
      const active = ticket?.lane === 'work' ? work.activeCards(row) : []
      body.replaceChildren(ticket ? duty.detail(ticket, row) : duty.marker(row, true), ...active, origin)
      if (!facts.has(row.key)) {
        origin.replaceChildren(el('p', 'muted', '正在打开原单…'))
        try {
          facts.set(row.key, (await request('detail', { row: row.key })).fields)
        } catch (error) { return origin.replaceChildren(el('p', 'warn', error.message), external('查看原单', row.url)) }
      }
      const cells = el('dl')
      for (const [key, value] of [['状态', row.state], ['提出人', row.by], ...facts.get(row.key)]) {
        if (value) cells.append(el('dt', '', key === '进度' ? '进度记录' : key), el('dd', value.length > 16 ? 'long' : '', linked(value)))
      }
      origin.replaceChildren(cells, rowTools(row, active.length))
      if (state.busy) busy(true)
    }
    async function expand() {
      if (opened.delete(mark)) {
        item.classList.remove('open')
        line.setAttribute('aria-expanded', 'false')
        return body.remove()
      }
      opened.add(mark)
      await open()
      if (opened.has(mark) && item.isConnected && item.getBoundingClientRect().bottom > list.getBoundingClientRect().bottom) {
        item.scrollIntoView({ block: item.offsetHeight > list.clientHeight ? 'start' : 'nearest' })
      }
    }
    line.setAttribute('aria-expanded', 'false')
    if (opened.has(mark)) open()
    return item
  }
  /** Lark hands a link back as [text](address). An address may carry brackets of its own, a sentence around it may too. */
  function linked(value) {
    const parts = []
    let at = 0
    for (const found of value.matchAll(/\[([^[\]]*)\]\((https:\/\/(?:[^\s()<>「」]|\([^\s()<>「」]*\))+)\)|https:\/\/[^\s<>「」。，、；：！？（）\]]+/gu)) {
      let [whole, name, url = whole] = found
      while (!name && url.endsWith(')') && url.split(')').length > url.split('(').length) url = whole = url.slice(0, -1)
      parts.push(value.slice(at, found.index), external(name || url, url))
      at = found.index + whole.length
    }
    return [...parts, value.slice(at)]
  }

  function show(content) {
    dialog.replaceChildren(content)
    dialog.closedBy = content.matches('.capture') ? 'any' : 'closerequest'
    const heading = dialog.querySelector('h2')
    if (heading) heading.id = 'form-title'
    if (!dialog.open) dialog.showModal()
  }
  dialog.oncancel = event => { if (state.busy && !dialog.querySelector('.goals')) event.preventDefault() }

  function field(form, label, input, aside) {
    input.setAttribute('aria-label', label)
    form.append(el('label', '', aside ? el('span', 'flex', el('span', 'fill', label), aside) : label, input))
    return input
  }
  function textField(form, label, key, hint, text = '', max = 2000, counter) {
    const node = el('textarea')
    node.rows = 3
    node.name = key
    node.required = true
    node.dataset.max = max // Not maxLength. The browser would cut the end off what he pastes and not say so.
    node.placeholder = hint
    node.value = text
    const over = el('small', 'bad')
    const count = () => {
      // Python counts Unicode code points, including a supplementary character as one.
      const length = [...node.value].length
      if (counter) {
        counter.textContent = length + ' / ' + max
        counter.classList.toggle('bad', length > max)
      }
      over.textContent = tooLong(node, length)
      over.hidden = !over.textContent
    }
    node.addEventListener('input', count)
    count()
    field(form, label, node, counter).after(over)
    return node
  }
  function tooLong(node, length) {
    const max = node.dataset.max
    if (!max || node.value.length <= max) return ''
    length ??= [...node.value].length
    return length > max ? '最多 ' + max + ' 字，现在 ' + length + ' 字。' : ''
  }
  /** What keeps a form from going out, in our own words. The browser says it in the system's language, on top of the buttons. */
  function amiss(form) {
    for (const node of form.elements) {
      if (!node.willValidate || node.closest('[hidden]')) continue
      const { badInput, valueMissing } = node.validity
      const name = '「' + (node.getAttribute('aria-label') || node.parentElement.textContent).replace(/（.*）$/, '') + '」'
      const text = badInput ? name + '没填完整。'
        : !valueMissing && (!node.required || node.value.trim()) ? '' : node.type === 'checkbox' ? '请先勾上' + name + '。'
          : name + (node.matches('select') ? '还没选。' : '还没写。')
      if (text || tooLong(node)) return { node, text } // Too long is already said under the field.
    }
  }
  function dateField(form, value = '') {
    const input = el('input')
    input.name = 'due'
    input.type = 'date'
    input.value = value
    return field(form, '截止日期（可选）', input)
  }

  function sheet(title, subtitle) {
    return el('form', '', el('div', '', el('h2', '', title), el('p', 'hint', subtitle)))
  }

  const launchOptions = window.hiveLaunch({ state, el, select, button, named, sessionFields })
  // Words that did not go through, by record and action. They come back with the form, and only success clears them.
  // What he picked beside them goes when he closes the form: next time it starts from the record as it is.
  const kept = new Map()
  dialog.addEventListener('close', () => {
    for (const [key, typed] of kept) kept.set(key, typed.filter(([name]) => name === 'text'))
  })
  const borrowed = new Set(['agent', 'model', 'effort', 'role-model', 'review', 'task'])
  const entries = form => [...new FormData(form)].filter(([name]) => !borrowed.has(name))
  function keep(form, key) {
    const plain = Object.fromEntries(entries(form)), typed = kept.get(key) || []
    form.addEventListener('input', () => {
      const now = entries(form).filter(([name, value]) => value !== plain[name])
      if (now.length) kept.set(key, now)
      else kept.delete(key)
    })
    for (const [name, value] of typed) {
      const node = [...form.elements].find(n => n.name === name && (n.type !== 'radio' || n.value === value))
      if (!node) continue
      if (node.type === 'radio') node.checked = true
      else node.value = value
      for (const event of ['change', 'input']) node.dispatchEvent(new Event(event, { bubbles: true }))
    }
  }

  const asSeen = ({ ref, state, owner, due, basis }) => ({ ref, state, owner, due, basis })
  function finish(form, action, { row, launch = false, submit, draft, preset, direct, lead } = {}) {
    const b = state.board, scope = b.scope
    const session = launch && launchOptions(form, action, preset)
    if (launch) {
      form.append(el('p', 'hint', '在 ' + state.project.name + ' · ' + (state.project.branch || '当前工作区') + ' 打开新对话，马上开始。'))
    } else if (!draft) {
      form.append(el('p', 'hint', '以 ' + (b.account || b.actor) + ' 的飞书身份写入 ' + state.project.name + '。'))
    }
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    error.hidden = true
    const say = (...words) => {
      error.hidden = false
      error.replaceChildren(...words)
      if (!dialog.open) show(form)
    }
    const ok = el('button', 'primary', submit || (launch ? '开始' : '确认写入'))
    ok.type = 'submit'
    const cancel = button('取消', 'secondary', () => dialog.close())
    const identity = draft && !launch && el('small', 'fill', '飞书身份 · ' + (b.account || b.actor))
    form.append(error, el('div', 'tools finish', identity, cancel, ok))
    form.noValidate = true
    const place = [row?.key || draftKey(state.project) + (form.elements.task?.value || preset + form.querySelector('h2').textContent), action].join('/')
    if (!draft) keep(form, place)
    // What this step goes by. Someone may change the record while the form is open.
    const seen = row && { ...asSeen(row), ...(action === 'delete' && { fingerprint: row.fingerprint }) }, read = row && facts.get(row.key)
    const idle = () => {
      if (draft) {
        ok.disabled = !!amiss(form)
        return
      }
      const now = Object.fromEntries(new FormData(form))
      ok.disabled = action === 'state' && !now.text?.trim() && ['state', 'owner', 'due'].every(name => (now[name] ?? row[name]) === row[name])
    }
    let heard // The line was about what he had filled in, so it goes once he changes that.
    form.addEventListener('input', () => {
      if (heard) error.hidden = true
      idle()
    })
    idle()
    const close = () => {
      ok.remove()
      cancel.textContent = '关闭'
      cancel.setAttribute('aria-label', '关闭')
    }
    form.onsubmit = async e => {
      e?.preventDefault()
      if (state.busy) return
      if (draft && !launch && scope !== state.board.scope) {
        say('飞书身份或表清单刚有变化，这次没写。请重新打开弹窗核对。')
        return close()
      }
      const wrong = amiss(form)
      heard = !!wrong
      if (wrong) {
        say(wrong.text)
        error.hidden = !wrong.text
        return wrong.node.focus()
      }
      const body = Object.fromEntries(new FormData(form)), said = body.text
      for (const name of ['agent', 'model', 'effort', 'role-model']) delete body[name]
      if (lead) body.text = lead + body.text // Never shown as if it were already an answer.
      busy(true)
      const original = ok.textContent
      ok.textContent = launch ? '正在打开…' : '正在核对…'
      if (direct) tell('正在打开会话…')
      else if (notice.querySelector('.good')) tell('') // About the last one. It must not pass for this one.
      for (const input of form.querySelectorAll('textarea,select,input')) input.disabled = true
      let reply
      try {
        reply = await request(launch ? 'launch' : 'write', { confirm: true, row: row?.key || '', action, ...(row && { seen }), ...(launch ? session(body) : {}), form: body })
      } catch (reason) {
        busy(false)
        if (direct) tell('')
        const lost = !row && !launch && !reason.sure && b.url // There is no record yet to look at.
        say(reason.message, lost ? external('飞书原表', b.url) : '')
        ok.textContent = original
        for (const input of form.querySelectorAll('textarea,select,input')) input.disabled = false
        if (direct) {
          const text = form.elements.text
          if (text.value !== draft.text) { // He may have gone on writing below. Update the counter and role as well.
            text.value = draft.text
            text.dispatchEvent(new Event('input', { bubbles: true }))
          }
          text.focus()
        }
        heard = reason.sure && !reason.review
        if (reason.recheck) {
          ok.replaceWith(button('重新读取', 'primary', () => {
            dialog.close()
            return library.renew()
          }))
          return
        }
        if (launch && (!reason.sure || reason.message.includes('已有委托'))) {
          dialog.onclose = () => { dialog.onclose = null; work.load() }
        }
        if (launch && !reason.sure) return close() // It may have opened. Keep the words here to copy, but do not open a second one.
        if (reason.review) {
          form.querySelector('input[name="review"]')?.parentElement.remove()
          const confirmation = work.checked('知道了，确定再开一个')
          Object.assign(confirmation.querySelector('input'), { name: 'review', value: reason.review, required: true })
          error.after(confirmation)
          confirmation.querySelector('input').focus()
        }
        // Whether it is gone only its own table can say, and that has been asked. This page may miss it for other reasons.
        if (action === 'delete' && !reason.changed && !reason.sure) {
          error.append(external('查看原单', row.url))
          close()
          return refresh(false, '', row, true)
        }
        if (row && (reason.changed || !reason.sure)) return again(reason)
        if (!reason.sure) ok.textContent = '飞书里没有，再写一次'
        return
      }
      busy(false)
      kept.delete(place)
      dialog.close()
      if (draft) {
        // What he typed while it was on its way is his next line.
        const rest = !direct ? '' : draft.text.startsWith(said) ? draft.text.slice(said.length).trimStart() : draft.text
        Object.assign(draft, { text: rest, fields: {} })
        renderComposer()
        if (!launch) {
          turnTo(body.owner && body.owner !== b.actor ? 'sent' : 'mine')
          input.focus({ preventScroll: true })
        }
      }
      if (launch) await work.load(reply.message + (reply.tracked ? '可在「进行中」查看。' : ''))
      else await refresh(false, reply.message, action === 'delete' ? null : row) // Nothing left to point at.
    }
    /** The record moved on, or nobody knows whether it was written. Reads it, then puts the same form and his words on what it says now. */
    async function again(reason) {
      const original = ok.textContent
      ok.disabled = true
      ok.textContent = '正在重新读取…'
      const body = Object.fromEntries(new FormData(form))
      const fresh = await refresh(false, '', row, true)
      if (!form.isConnected || !dialog.open) return
      ok.textContent = original
      idle()
      if (!fresh) return
      const now = state.board.rows.find(r => r.key === row.key) || body.version && state.board.rows.find(r => r.ref === row.ref && r.kind === row.kind)
      if (now && !reason.changed && landed(body, now)) {
        kept.delete(place)
        dialog.close()
        const is = '现在是「' + now.state + '」。'
        return tell(row.ref + (body.version ? ' 换到 ' + body.version + ' 了，' + is : now.state === row.state && body.text ? ' 备注记下了。' :
          (body.text || body.state ? ' 写进去了，' : ' ') + is), 'good', now.url)
      }
      if (!now || ![...now.actions, ...now.intents].includes(action)) {
        say(reason.message, external('查看原单', row.url))
        return close()
      }
      if (['discuss', 'handle'].includes(action)) taskForm(action, now)
      else actionForm(action, now, launch)
      const line = dialog.querySelector('.error'), text = dialog.querySelector('textarea')
      line.hidden = false
      line.replaceChildren(reason.changed ? reason.message + '看过再提交一次。' : '刚才没能确认写没写成。重新读到了，现在是「' + now.state + '」。没写进去再提交一次。', external('查看原单', now.url))
      text?.focus()
      text?.setSelectionRange(text.value.length, text.value.length)
    }
    /** Nobody heard whether it was written. The record says so: what he picked is on it, and his words now end one of its cells. */
    function landed(body, now) {
      const picked = ['state', 'owner', 'due'].filter(name => name in body && body[name] !== row[name])
      if (body.version) return !halfway(now) && (now.place || state.board.version) === body.version
      if (!picked.every(name => now[name] === body[name])) return false
      const plain = value => value.replace(/\s+/g, ' ').trim(), words = plain(body.text || '')
      // Anyone may have changed the state meanwhile. Where he wrote something, only his words tell.
      if (!words) return !!picked.length || action !== 'nudge' && now.state !== row.state
      return !!read && (facts.get(row.key) || []).some(([name, value]) =>
        plain(value).endsWith(words) && value !== read.find(([other]) => other === name)?.[1])
    }
    if (direct) return form.onsubmit()
    show(form)
  }

  // 改成这个状态意味着什么 · 要写的那句。同一个词在不同的表里意思不同，先找带类型的。
  const states = {
    已确认: ['需求认下了，可以开工。'],
    进行中: ['正在做。'],
    '需求//进行中': ['已经在做了。只改状态，不会启动 Hive 开发。'],
    '需求/进行中/已确认': ['放回去，还没开始。'],
    '需求/不做/已确认': ['重新要做，放回可开工。'],
    '需求//待确认': ['先不认，放回待确认。'],
    '待办/待确认/进行中': ['退回去接着做。', '哪里没过，还差什么'],
    阻塞: ['卡住了，暂时做不下去。', '卡在哪，还差什么'],
    '需求//已验收': ['你自己看过、确认做成了再选，不再走测试。', '做成了什么，在哪里看'],
    验收未过: ['没做成，退回去接着改。', '哪里没过，还差什么'],
    不做: ['以后也不做。', '为什么不做'],
    待办: ['放回去，还没开始。'],
    '待办/已完成/进行中': ['重新打开，接着做。', '为什么重新打开'],
    '待办/已取消/进行中': ['重新打开，接着做。', '为什么重新打开'],
    '待办//待确认': ['做完了，请提出人确认。', '交付了什么，结果在哪里'],
    已完成: ['做完了，这条待办结束。', '做成了什么，结果在哪里'],
    已取消: ['不用做了，这条待办结束。', '为什么取消'],
    已排: ['已经安排人修，不会启动修复。'],
    待验收: ['修好了，等复测。'],
    重开: ['没修好，退回去接着修。', '看到了什么'],
    'Bug/不修/重开': ['还是要修，放回去。', '为什么又要修'],
    已修: ['你提的 Bug，你自己看过、确认好了再选。'],
    不修: ['以后也不修。', '为什么不修'],
    已回: ['把回复交给提问的人。', '回复内容'],
    开着: ['还没说清，请对方接着回。', '还要问什么'],
    关了: ['这件事说清了，内容和回复都保留。'],
    线索: ['先记着，还没排。'],
    待排: ['要做，等着排进版本。'],
    在做: ['正在做。'],
    做成: ['这条链路走通了。'],
    搁置: ['先停下。', '为什么停'],
    有结论: ['查清楚了。', '结论是什么'],
    不查了: ['不再查了。', '为什么不查了']
  }
  const blocks = row => row.waiting.length ? row.waiting.join('、') + ' 要等这条做完才能做，记得一起安排。' : ''
  const scene = '怎么算做好'
  function relabel(node, label) {
    node.parentElement.firstChild.data = label
    node.setAttribute('aria-label', label)
  }
  function stateForm(row) {
    const node = row.kind === '节点', { version } = state.board
    const form = sheet(caption('state', row), [row.ref, row.title].filter(Boolean).join(' '))
    const hint = el('p', 'hint')
    if (!node) form.append(work.hint(row) || '', pick('状态', 'state', row.states.map(s => [s, s === row.state ? s + '（现在）' : s]), row.state, choose), hint)
    const text = !node && textField(form, '', 'text', '写入原单…', '', 1000)
    const due = row.dated && dateField(form, row.due)
    if (due) relabel(due, row.dated)
    const members = state.board.members.filter(name => name.toLowerCase() !== row.owner.toLowerCase())
    const owner = row.assign && field(form, '负责人', select('owner', [[row.owner, row.owner || '还没人认领'], ...members], row.owner))
    const others = [due, owner].filter(Boolean)
    function choose(state) {
      const same = state === row.state, closed = ['已验收', '不做', '已完成', '已取消', '已修', '不修'].includes(state)
      const also = !closed && [due && '日期', owner && '负责人'].filter(Boolean).join('、')
      let [what, ask] = same ? ['状态不变。可以只写一句说明' + (also ? '，或改下面的' + also : '') + '。']
        : states[[row.kind, row.state, state].join('/')] || states[row.kind + '//' + state] || states[state] || ['']
      let more = ''
      if (row.kind === '需求') {
        if (same && row.place && state === '已确认') more = '还没排进本版。先用「换版本」换到 ' + version + '，才能改成「进行中」。'
        if (state === '不做') more = (row.moves.length ? '只是这版不做，用「换版本」。' : '') + blocks(row)
        if (state === '已确认' && !same && !row.place) more = duty.startHint()
        if (same && row.groups.version === '往期待验收' && ['待测试', '待验收'].includes(state) && row.moves.includes(version)) {
          more = '没过的，先用「换版本」换到 ' + version + '，再改成「验收未过」。'
        }
        if (state === '已验收' && !same && !row.must.includes(state)) what = '已经有验收证据，你确认做成了。'
        if (row.scene.includes(state)) [ask, more] = [scene, '这条还没写验收场景，补一句。']
      }
      if (row.kind === '链路' && state === '做成' && row.waiting.length) more = '还有 ' + row.waiting.length + ' 条需求没做完：' + few(row.waiting) + '。'
      if (row.kind === '调研' && same) more = '说明接在「结论」后面。'
      // Say who has the word that is missing from the list.
      if (row.kind === 'Bug' && same && state === '待验收' && !row.states.includes('已修')) more = '「已修」由提出人 ' + (row.by || '（没写）') + ' 来标，或点「请 Hive 复测」。'
      if (row.kind === 'Bug' && state === '已排' && !row.owner) more = '还没人认领，在下面选一个人。'
      if (row.kind === '待办' && row.assign && !row.states.includes('已完成')) more = '「已完成」由提出人 ' + (row.by || '（没写）') + ' 来确认。'
      if (row.kind === '沟通' && state === '关了' && (!row.owner || /[,，、]/.test(row.owner))) more = '这条发给了不止一个人，关了以后大家都看不到。'
      hint.textContent = what + more
      text.required = row.must.includes(state)
      relabel(text, text.required ? ask || '说明' : '说明（可不填）')
      for (const node of others) node.parentElement.hidden = closed
    }
    if (!node) choose(row.state)
    finish(form, 'state', { row, submit: '确认写入' })
  }
  const few = refs => refs.slice(0, 5).join('、') + (refs.length > 5 ? ' 等' : '')
  function laterForm(row) {
    const { version } = state.board
    const form = sheet(caption('later', row), [row.ref, row.title].join(' '))
    if (halfway(row)) {
      form.append(el('p', '', '上次从需求池挪到 ' + row.moves[0] + '，只挪了一半，现在两边各有一行。接着挪完就只剩版本里这行，要一分钟左右。'))
      const to = el('input')
      Object.assign(to, { type: 'hidden', name: 'version', value: row.moves[0] })
      form.append(to)
      return finish(form, 'later', { row, submit: '接着挪完' })
    }
    const hint = el('p', 'hint')
    const choose = to => {
      const under = ['进行中', '阻塞', '待测试', '验收未过'].includes(row.state) && to !== version
      hint.textContent = (under ? '它还在办，换走后状态改回「' + (row.scene.length ? '待确认' : '已确认') + '」，任务和进度留着。' : '状态不变。') +
        (row.place === '需求池' ? '从需求池换出来要一分钟左右。' : row.place ? '' : '换走后到「以后的需求」里找。' + blocks(row)) +
        (to === version && row.state === '已确认' ? duty.startHint() : '')
    }
    form.append(el('p', '', row.place === '需求池' ? '现在在需求池。' : row.place === '没排版本' ? '现在没排版本。' : '现在排在 ' + (row.place || version + '（本版）') + '。'),
      pick('换到', 'version', row.moves.map(v => [v, v === version ? v + '（本版）' : v]), row.moves[0], choose), hint)
    choose(row.moves[0])
    textField(form, '为什么换（可不填）', 'text', '写入原单…', '', 1000).required = false
    finish(form, 'later', { row, submit: '确认写入' })
  }

  function rowTools(row, withProgress = false) {
    const bar = el('div', 'tools')
    const controls = el('div', 'flex record-tools')
    const shortcuts = el('div', 'flex shortcuts')
    const symbols = { nudge: 'bell', note: 'note', inspect: 'activity' }
    if (!state.stale) {
      const claim = work.linked(row)
      if (!withProgress) bar.append(work.strip(row) || '')
      if (row.intents.includes('discuss')) bar.append(taskTools(row))
      for (const action of [...row.actions, ...row.intents]) {
        if (action === 'discuss' || action === 'handle') continue
        const launch = row.intents.includes(action)
        if (claim && launch && action !== 'inspect') continue
        const go = () => action === 'start' || action === 'close' && row.groups.mine === '知会' ? once(action, row) : actionForm(action, row, launch)
        if (symbols[action]) shortcuts.append(glyph(labels[action], symbols[action], go))
        else {
          // While its chat waits for an answer, that comes first.
          const cls = launch ? 'link' : ['return', 'state', 'later', 'delete'].includes(action) || work.asks(row) ? 'secondary' : 'primary'
          controls.append(button(caption(action, row), cls, go))
        }
      }
    }
    shortcuts.append(external('查看原单', row.url, true))
    controls.append(shortcuts)
    bar.append(controls, row.hint ? el('p', 'hint', row.hint) : '')
    return bar
  }
  /** A step with nothing to fill in is written on the click itself. 改状态 takes it back. */
  async function once(action, row) {
    busy(true)
    tell('正在写入 ' + row.ref + '…')
    try {
      const reply = await request('write', { confirm: true, row: row.key, action, seen: asSeen(row), form: {} })
      busy(false)
      return refresh(false, reply.message, row)
    } catch (error) {
      busy(false)
      if (error.recheck) return
      tell(error.message, 'bad', row.url)
      if (error.changed || !error.sure) return refresh(false, '', undefined, true)
    }
  }

  function taskTools(row, task, delegate = true) {
    const buttons = el('div', 'flex task-tools')
    for (const action of ['discuss', 'handle']) {
      if (row && (!row.intents.includes(action) || action === 'handle' && work.linked(row)) || action === 'handle' && !delegate) continue
      buttons.append(button(labels[action], 'secondary fill', () => taskForm(action, row, task),
        icon(action === 'handle' ? 'list' : 'chat'), labels[action]))
    }
    return buttons
  }

  function taskForm(action, row, task) {
    const form = sheet(labels[action], row ? [row.ref, row.title].join(' ') : work.titled(task))
    if (task) form.querySelector('.hint').title = task
    const delegate = action === 'handle'
    if (delegate) {
      const scope = {
        work: '没写到的，照原单办归你的部分，可以改文件和更新飞书进展。',
        open: '没写到的，只查清要不要修、该归谁，不动手。',
        follow: '没写到的，只查进度和卡点、备材料，不动原单。',
        review: '没写到的，只核对交付、列缺口，不动原单。',
        local: '没写到的，沿用原任务处理卡点，不另起任务。'
      }
      form.append(el('p', '', '你写了什么就照你写的办。' + scope[task ? 'local' : row.handling]),
        el('p', 'hint', '只办这一条。没说的对外发送、合进 main 和发布，都先问你。'))
      textField(form, '交办说明（可选）', 'text', '例如「改到周五，帮我催他一声」').required = false
    } else {
      form.append(el('p', '', (row ? 'AI 先读这条原单' : 'AI 先看这条任务的进度') + '，再照你说的办。'))
      textField(form, '想说什么（可选）', 'text', '例如「可以，过了」。留空就先讲讲这条。').required = false
    }
    form.append(work.hint(row) || '', !delegate && work.earlier(row ? row.workId : 'dev:' + task) || '')
    if (task) {
      const input = el('input')
      Object.assign(input, { type: 'hidden', name: 'task', value: task })
      form.append(input)
    }
    finish(form, action, { row, launch: true, submit: delegate ? '确认交办' : '开始讨论' })
  }

  function actionForm(action, row, launch) {
    if (action === 'state') return stateForm(row)
    if (action === 'later') return laterForm(row)
    const form = sheet(caption(action, row), [row.ref, row.title].join(' '))
    const hints = {
      deliver: row.states.includes('已完成') ? '做完了，这条待办结束。' : '交给提出人 ' + row.by + ' 确认。',
      accept: row.kind === '待办' ? '核对交付结果后，确认这条待办已完成。' : row.kind === 'Bug' ? '你看过，确认修好了。状态改成已修。'
        : '核对验收场景和实际证据后，记录本人验收通过。',
      confirm: duty.confirmHint(row),
      close: '关闭这条沟通，原来的内容和回复保留。',
      ask: '重新打开这条，对方会再看到。',
      delete: '这行没写内容。从飞书的' + row.kind + '表里删掉，别人那边也不再出现。',
      nudge: row.chased ? row.chased.slice(5) + ' 催过 ' + row.owner + '，还没回。再催一次，写在上次那条催办下面。'
        : '在飞书沟通表给 ' + row.owner + ' 记一条催办，说明还差什么。',
      inspect: '助理读原单，说清做到哪、卡在哪、下一步归谁。不改文件、不写表、不派工。',
      explore: '交给产品经理。从这条原单开始梳理材料，定下一步。',
      test: '交给测试负责人，只测，不修。',
      develop: duty.deliveryHint() || 'AI 先读原单，没写明的跟你确认，再安排开发。可能修改代码和更新原单。',
      fix: '只修这一条' + (row.owner ? '' : '，归属先写成你') + '。可能修改代码和更新原单。'
    }
    if (hints[action]) form.append(el('p', '', hints[action]))
    if (launch && action !== 'inspect' || ['accept', 'return'].includes(action)) form.append(work.hint(row) || '')
    if (launch && action !== 'inspect') {
      textField(form, action === 'explore' ? '想弄清什么（可选）' : '还有什么要说的（可选）', 'text',
        action === 'explore' ? '例如「到底谁来约，别的先不管」' : '照原单办就不用填').required = false
      form.append(el('p', 'hint', '开始后在「进行中」看进展。'))
    }
    if (launch && ['develop', 'fix', 'test'].includes(action)) {
      const caution = environment.before(action === 'test' ? 'qa' : 'develop')
      if (caution) form.append(caution)
    }
    const fields = { deliver: '交付了什么，结果在哪里', return: '哪里没过，还差什么', note: '追加备注', reply: '回复内容', ask: '还要问什么' }
    if (action === 'confirm' && row.scene.length) textField(form, scene, 'text', '例如，在测试地址上能登录、能退出', '', 1000)
    if (fields[action]) textField(form, fields[action], 'text', '写入原单…', '', ['return', 'note', 'ask'].includes(action) ? 1000 : 2000)
    if (action === 'close') textField(form, '回一句（可不填）', 'text', '写入原单…', '', 1000).required = false
    finish(form, action, { row, launch, submit: launch ? '开始' : labels[action] })
  }

  const draftKey = (project, part = '') => [project.repo, project.branch, part].join('\n')
  /** `part` keeps the words of another form apart from the line at the bottom. */
  function currentDraft(part = '') {
    const key = draftKey(state.project, part)
    if (!drafts.has(key)) drafts.set(key, { text: '', fields: {} })
    return drafts.get(key)
  }
  // A form started from an empty box has its own draft. An unrelated chat must not erase it.
  function formDraft(mode) {
    const line = currentDraft()
    return mode === 'assign' || !line.text ? currentDraft(mode) : line
  }

  function composerSheet(action, title = labels[action]) {
    const chat = action === 'chat'
    const heading = el('h2', 'flex fill', icon(chat ? 'newChat' : action), title)
    const route = el('p', 'flex hint destination', icon(chat ? 'repo' : 'table'),
      el('span', '', (chat ? '项目' : '飞书') + ' / ' + state.project.name + ' / ', el('strong', '', chat ? 'Hive 会话' : quickRecords[action].table)))
    return el('form', 'capture ' + action, el('div', '',
      el('div', 'flex', heading, glyph('关闭弹窗', 'close', () => dialog.close())), route))
  }

  function focusWords(text) {
    text.focus({ preventScroll: true })
    text.setSelectionRange(text.value.length, text.value.length)
    dialog.scrollTop = 0
  }

  /** Enter uses only the bottom line. Its form is shown for corrections only if the launch fails. */
  function chatForm(direct = false, draft = direct ? currentDraft() : formDraft('newChat')) {
    const form = composerSheet('chat')
    const original = direct ? draft.text : draft.fields.chat?.text ?? draft.text
    const text = textField(form, '给 Hive 的话', 'text', '想讨论什么？', original, 2000, el('small'))
    text.addEventListener('input', () => {
      if (direct) {
        Object.assign(draft, { text: text.value, fields: {} })
        renderComposer()
      } else {
        draft.fields.chat = { text: text.value }
        ready()
        store()
      }
    })
    const result = finish(form, 'chat', { launch: true, draft, direct, submit: '打开会话' })
    if (!direct) focusWords(text)
    return result
  }

  function recordForm(mode) {
    const b = state.board, draft = formDraft(mode)
    const action = mode === 'assign' ? 'todo' : mode
    const { label, hint } = quickRecords[action], defaults = draft.fields[mode] || {}
    const form = composerSheet(action, mode === 'assign' ? '交给同事' : labels[action])
    const text = textField(form, label, 'text', hint, defaults.text ?? draft.text, action === 'bug' ? 200 : 2000, el('small'))
    let owner
    if (action !== 'idea') {
      const other = mode === 'assign' || action === 'question'
      const options = b.members.filter(n => !other || n.toLowerCase() !== b.actor.toLowerCase())
        .map(n => [n, n === b.actor ? n + '（我）' : n])
      if (other || action === 'bug' || defaults.owner && !b.members.includes(defaults.owner)) {
        const prompt = other ? (options.length ? '选择同事' : '暂无其他项目成员') : '选择项目成员'
        options.unshift(['', prompt])
      }
      owner = select('owner', options, defaults.owner ?? (mode === 'todo' ? b.actor : ''))
      owner.required = true
      if (action === 'bug') {
        const mine = button('指派给我', 'link', () => {
          owner.value = b.actor
          owner.dispatchEvent(new Event('input', { bubbles: true }))
          owner.focus()
        })
        const update = () => {
          mine.disabled = owner.value === b.actor
          mine.textContent = mine.disabled ? '已选自己' : '指派给我'
          mine.setAttribute('aria-label', mine.textContent)
        }
        owner.oninput = update
        update()
        owner.id = 'bug-owner'
        const title = el('label', 'flex fill', '负责人', el('small', 'bad', '必填'))
        title.htmlFor = owner.id
        owner.setAttribute('aria-label', '负责人')
        form.append(el('div', 'field bug-owner', el('div', 'flex', title, mine), owner))
      } else if (action === 'todo') {
        const pair = el('div', 'pair')
        field(pair, '负责人', owner)
        dateField(pair, defaults.due)
        form.append(pair)
      } else field(form, '问谁', owner)
    }
    if (action === 'bug' || action === 'todo') {
      form.append(pick(action === 'bug' ? '严重程度' : '优先级', 'priority', ['低', '中', '高'].map(v => [v, v]), defaults.priority || '中'))
    }
    if (action === 'todo') Object.assign(textField(form, '期望交付（可不填）', 'expected', '例如，测试报告或链接', defaults.expected, 500),
      { rows: 1, required: false })
    if (action === 'idea') form.append(el('p', 'hint', '先记为提案，可以稍后再转成需求。'))
    if (action === 'question') form.append(el('p', 'hint', '问题会出现在对方工作台的「等我处理」中。'))
    // Edits in a sheet belong to that sheet. Cancelling must leave exactly the original line for Hive.
    form.oninput = () => {
      draft.fields[mode] = Object.fromEntries(new FormData(form))
      ready()
      store()
    }
    finish(form, action, { draft, submit: mode === 'assign' ? '确认交办' : '写入飞书' })
    if (text.value.trim() && !tooLong(text) && owner && !owner.value) owner.focus()
    else focusWords(text)
  }

  // One field for as long as the panel is open. A redraw leaves the cursor, and half a word in the input method, alone.
  const input = el('textarea', 'fill'), kinds = el('div', 'kinds fill')
  const chat = glyph('新建 Hive 会话', 'newChat', () => chatForm())
  const send = button('发送给 Hive', 'send', () => chatForm(true), icon('send'))
  chat.setAttribute('aria-haspopup', 'dialog')
  send.setAttribute('aria-keyshortcuts', 'Enter')
  const composer = el('div', 'composer', input, el('div', 'tools', kinds, chat, send))
  input.rows = 1
  input.placeholder = '问 Hive，按回车进入项目会话…'
  input.setAttribute('aria-label', '工作台输入框')
  input.oninput = () => {
    // A different line starts fresh, without the previous assignee or due date.
    Object.assign(currentDraft(), { text: input.value, fields: {} })
    grow()
    ready()
    store()
  }
  input.onkeydown = e => {
    if (e.key === 'Enter' && !e.isComposing && e.keyCode !== 229 && !e.shiftKey) {
      e.preventDefault()
      if (!e.repeat && !state.busy && !send.disabled) send.click()
    }
  }
  function grow() {
    input.style.height = 'auto'
    input.style.height = input.scrollHeight + 'px'
  }
  window.addEventListener('resize', grow)
  function ready() {
    if (state.busy || !state.board) return
    chat.disabled = state.stale
    send.disabled = state.stale || !input.value.trim()
    for (const b of [...kinds.children, chat]) {
      const kind = b.dataset.kind || 'chat'
      const pending = !!formDraft(b === chat ? 'newChat' : kind).fields[kind]?.text
      b.classList.toggle('dot', pending)
      if (pending) b.setAttribute('aria-description', '有未提交的草稿')
      else b.removeAttribute('aria-description')
    }
  }
  function renderComposer() {
    const b = state.board
    if (!b) return footer.replaceChildren()
    const draft = currentDraft()
    if (input.value !== draft.text) input.value = draft.text
    redraw(kinds, () => {
      kinds.replaceChildren()
      if (!b.scope && !b.unread) return
      for (const [kind, { table }] of Object.entries(quickRecords)) {
        const quick = button(labels[kind], 'pill ' + kind, () => recordForm(kind), icon(kind), labels[kind])
        quick.dataset.kind = kind
        quick.disabled = state.stale || !b.tables.includes(table)
        quick.setAttribute('aria-haspopup', 'dialog')
        kinds.append(quick)
      }
    })
    if (composer.parentNode !== footer) footer.replaceChildren(composer)
    grow()
    ready()
    store()
  }
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && state.page === 'upgrades' && !state.busy && !dialog.open) return top.querySelector('button')?.click()
    if (e.key === 'Escape' && state.page === 'settings' && !state.busy && !dialog.open && !e.target.matches('input, textarea, select')) closeSettings()
    if (e.key === '/' && !e.metaKey && !e.ctrlKey && !dialog.open && !e.target.matches('input, textarea, select') && state.board && state.page === 'desk') {
      e.preventDefault()
      if (state.searching) finder.focus()
      else seek(true)
    }
  })
  library.discover(true)
})()
