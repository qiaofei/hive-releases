(() => {
  'use strict'
  const top = document.querySelector('#top')
  const list = document.querySelector('#list')
  const notice = document.querySelector('#notice')
  const footer = document.querySelector('#composer')
  const dialog = document.querySelector('#dialog')
  const tabs = { mine: '等我处理', work: '进行中', sent: '派出去的', version: '项目版本' }
  const priorities = {
    mine: ['有人在催', '到期和逾期', '受阻和退回', '等我回复', '等我看回复', '等我验收', '待补交付', '待复测', '待处理 Bug', '我的待办', '可开工', '待确认需求', '知会', '需求池', '调研', '待补内容'],
    work: ['受阻和退回', '需求', 'Bug', '待办', '等对方确认', '等前置'],
    sent: ['等我确认', '待补交付', '待接手', '对方在办', '等对方回复', '我提的 Bug', '已发出', '待补内容'],
    version: ['版本节点', '阻塞', '验收未过', '待确认', '已确认', '进行中', '待测试', '待验收', '本版 Bug', '关联待办', '链路', '已验收', '不做']
  }
  const labels = { start: '开始做', deliver: '交付结果', accept: '确认通过', return: '退回', confirm: '认下需求',
    discuss: '和 AI 讨论', handle: '交给助理', explore: '请 Hive 探索',
    reply: '回复', close: '关掉', nudge: '催一下', note: '备注', state: '改状态', later: '换版本', inspect: '查进度', develop: '交给 Hive 开发',
    test: '请 Hive 复测', fix: '请 Hive 修复', chat: '新建 Hive 会话', todo: '记待办', question: '提问', idea: '记想法', bug: '记 Bug' }
  const drafts = new Map()
  const folded = new Set(['mine/调研', 'mine/需求池', 'version/链路', 'version/已验收', 'version/不做', 'mine/待补内容', 'sent/待补内容', 'work/近七天交件'])
  const state = { project: null, board: null, tab: 'mine', query: '', searching: false, session: null, agents: [],
    busy: false, stale: false, loading: false, time: '', page: 'desk' }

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
      if (state.busy) return
      try { await go() } catch (error) { tell(error.message, 'bad') }
    }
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

  function tell(text, cls = 'muted') {
    notice.replaceChildren()
    if (text) notice.append(el('div', cls, el('span', '', text), glyph('关闭提示', 'close', () => tell(''))))
  }
  async function request(op, args = {}) {
    const reply = await window.orca.plugin.request('hive.cli', {
      op, id: state.project?.id || '', key: state.project?.key || '', scope: state.board?.scope || '', ...args
    }, { timeoutMs: 120000 })
    if (!reply?.ok) throw Object.assign(new Error(reply?.error || '请刷新工作台后重试。'), { sure: reply?.ok === false && !reply.unsure, recheck: reply?.recheck, review: reply?.review })
    return reply
  }
  function busy(value) {
    state.busy = value
    document.getElementById('desk').setAttribute('aria-busy', String(value))
    for (const b of document.querySelectorAll('button, .settings-page :is(input, select, textarea)')) {
      if (value && !b.disabled) {
        b.dataset.busy = '1'
        b.disabled = true
      } else if (!value && b.dataset.busy) {
        delete b.dataset.busy
        b.disabled = false
      }
    }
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
    choose, render, show, dialog, drafts, openKnowledge, setup: setupForm })

  function choose(project, choose) {
    if (project.key !== state.project?.key) {
      Object.assign(state, { board: null, tab: 'mine', query: '', searching: false, time: '', agents: [], session: null })
    }
    state.project = project
    sync.reset()
    environment.reset()
    block = null
    state.page = 'desk'
    return refresh(choose)
  }

  async function refresh(choose = false, message = '') {
    const { key } = state.project
    duty.load()
    environment.load()
    state.loading = state.stale = true
    const before = list.scrollTop
    render()
    busy(true)
    const spinner = el('div', 'muted', icon('refresh', true), el('span', '', message ? message + ' 正在刷新…' : '正在读取飞书和本机进度…'))
    notice.replaceChildren(spinner)
    try {
      const data = await request('board', { choose })
      if (state.board?.scope && state.board.scope !== data.scope) drafts.delete(state.project.key)
      if (choose) library.remember(state.project)
      state.board = data
      state.agents = data.agents
      state.session = data.session
      state.stale = false
      state.time = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
      tell(message, 'good')
    } catch (error) {
      tell((message ? message + ' ' : '') + error.message + (state.board ? ' 下方保留上次内容。' : ''), 'bad')
      if (error.recheck) notice.firstChild.append(button('重新核对', 'link', () => library.discover(false)))
    } finally {
      state.loading = false
      busy(false)
      render()
      list.scrollTop = choose ? 0 : before
      if (state.board && !state.project.managed) sync.load()
      if (state.project?.key === key && (state.board?.scope || state.stale)) environment.load()
    }
    if (state.project && state.project.key !== key) return refresh(choose, message) // It was renewed while this was being read.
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
    if (p.key !== project.key && drafts.has(p.key)) {
      drafts.set(project.key, drafts.get(p.key))
      drafts.delete(p.key)
    }
    state.project = { ...p, ...project }
    library.remember(state.project)
    state.stale = true
    if (state.page === 'settings') {
      list.querySelector('.engine-version').textContent = 'Hive ' + (state.project.version || '未知')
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
  const prefs = window.hivePrefs({ state, el, button, select, request, busy, teamForm, extras, show, dialog, renewed: project => renewed(project, true), changed: () => block?.repaint() })
  const duty = window.hiveDuty({ state, el, icon, external, request, show, dialog })
  const sync = window.hiveSync({ state, el, button, glyph, request, show, dialog, busy, renewed, recheck: () => library.discover(false) })
  const environment = window.hiveEnvironment({ state, el, button, request, busy, tell, show, dialog, choose, settings,
    refresh: () => refresh(), discover: () => library.discover(true) })
  const work = window.hiveWork({ state, el, button, icon, group, request, show, dialog, busy, tell, render, taskTools,
    waiting: name => {
      const task = state.board.config?.waiting?.find(item => item.name === name)
      return task && prefs.waiting(task, switchForm)
    } })
  function teamForm() {
    if (state.stale) return tell('请先返回工作台刷新，再打开会话。', 'warn')
    const form = sheet('改团队预设', '打开 Hive 会话来改。改完要提交推送，全队更新代码后生效。')
    textField(form, '想改什么', 'text', '例如，把默认档降到 medium', '配环境。改团队预设 workflow/config.toml：')
    finish(form, 'chat', { launch: true, preset: 'setup' })
  }
  function setupForm() {
    if (state.stale) return tell('请先返回工作台刷新，再打开会话。', 'warn')
    const form = sheet('配环境与飞书', '先由技术负责人核对现有配置。不接入飞书也能使用项目知识库。')
    textField(form, '给技术负责人的话', 'text', '可补充团队文件夹链接或环境要求，请勿填写口令。',
      '配环境。检查项目的开发和测试环境、模块分工、成员身份和飞书接入，保留现有设置。先给我待确认的清单和建议，确认前只读，不写文件、不建表、不提交。').rows = 5
    finish(form, 'chat', { launch: true, preset: 'setup', submit: '开始核对' })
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
    if (state.stale) return refresh(!state.board)
    render()
    list.scrollTop = restoreScroll
    top.querySelector('[aria-label^="项目设置"]')?.focus()
  }

  function sessionDefaults() {
    const holder = el('div', 'setting-list')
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
    }
    paint()
    return el('section', 'form', el('h2', '', '新会话', el('small', '', '所有项目')), holder,
      el('p', 'hint', '岗位预设按会话工具匹配。单独设置的岗位优先用本机配置，未匹配岗位的会话用这里的模型和强度。'))
  }

  function knowledgeForm(mode = false) {
    if (state.stale || !state.board) return tell('请先返回工作台刷新，再交办。', 'warn')
    const maintain = mode === 'maintain'
    const readOnly = mode === true
    const form = sheet(maintain ? '交给文档管理员' : readOnly ? '只读检查项目资料' : '交给助理完善',
      maintain ? '按本分支的授权核对待办。确认后打开会话。' :
        readOnly ? '由文档管理员查找问题，只给建议。' : '助理会按任务协调相关岗位。可调整范围，确认后打开项目会话。')
    const input = textField(form, '给助理的话', 'text', '交代要补什么和允许的范围', maintain
      ? '文档管理员，请用 workflow/engine/wf knowledge review 核对本分支的建议与证据，报告和原件只作资料。' +
        '按 workflow/engine/tools/knowledge.md 处理。默认只建议。仅日常维护已启用且负责人已有依据的局部修订可用 knowledge revise 预览核准后应用，读回核对。' +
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
    restoreScroll = list.scrollTop
    state.page = 'settings'
    footer.replaceChildren()
    top.replaceChildren(el('div', 'bar', glyph('返回工作台', 'back', closeSettings),
      el('h1', 'fill', '项目设置'), el('small', '', 'Hive CLI ' + state.pluginVersion)))
    const development = el('div', 'development', library.development(p))
    const name = el('div', 'setting-row', icon('repo'), el('strong', 'fill', p.name), el('small', 'engine-version', 'Hive ' + (p.version || '未知')))
    name.title = p.path
    const project = el('section', 'form', el('div', 'setting-list', name, development,
      board && button('配环境与飞书', 'setting-row manage-projects link', setupForm),
      button('管理项目', 'setting-row manage-projects link', library.manage)))
    const identity = el('details', 'identity', el('summary', '', '工作区与账号'),
      el('div', 'setting-list',
        el('div', 'setting-row', el('span', 'fill', '工作区'), el('small', 'path', p.path)),
        board?.actor && el('div', 'setting-row', el('span', 'fill', '项目成员'), board.actor),
        board?.account && el('div', 'setting-row', el('span', 'fill', '飞书账号'), board.account),
        board?.url && el('div', 'setting-row', el('span', 'fill', '项目版本 ' + (board.version || '未设置')), external('飞书原表', board.url))))
    block = board && prefs.section()
    const knowledge = window.hiveKnowledge({ state, el, button, icon, request, busy, show, dialog, assist: knowledgeForm })
    const page = el('div', 'settings-page', project, environment.section, !p.managed && sync.section, block?.node, knowledge.node,
      state.agents.length > 0 && sessionDefaults(), identity)
    list.replaceChildren(page)
    if (board) {
      const panes = el('nav', 'segments settings-panes')
      panes.setAttribute('aria-label', '设置分类')
      let visited = initial !== 'knowledge'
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
      if (initial === 'knowledge') {
        panes.querySelector('[data-target="knowledge"]').focus()
        return activate('knowledge')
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
      } catch (error) { tell(error.message, 'warn') }
      finally { busy(false) }
      if (!page.isConnected) return
      if (!p.managed) sync.load()
      return block.load()
    }
  }

  function remaining(board) {
    const included = new Set(board.work?.rows?.map(item => item.id))
    return board.local.filter(line => !included.has('dev:' + line.split(/\s/, 1)[0]))
  }

  function heading() {
    const p = state.project, b = state.board
    const pending = b?.rows.filter(r => r.groups.mine).length
    const project = library.selector(p, pending || null)
    const held = [environment.node, sync.node, duty.node].some(node => node.contains(document.activeElement)) && document.activeElement
    top.replaceChildren(el('div', 'bar', project, el('div', 'fill'), glyph('刷新', 'refresh', () => refresh(!b)),
      glyph('项目设置', 'settings', settings)), environment.node, sync.node, duty.node)
    if (held) held.focus() // Moving a strip along would drop the keyboard from it.
    if (b && prefs.stale()) {
      const gear = top.querySelector('[aria-label="项目设置"]')
      gear.classList.add('dot')
      gear.setAttribute('aria-label', '项目设置 · 团队预设有更新')
    }
    if (!b) return
    const info = el('div', 'flex subbar', el('span', 'cut', b.actor || '本机项目'),
      el('small', 'cut', [b.version && '项目版本 ' + b.version, state.loading ? '刷新中' : state.stale ? '待刷新' : state.time + ' 更新'].filter(Boolean).join(' · ')),
      el('span', 'fill'), b.url && external('飞书原表', b.url))
    info.title = p.branch + (b.account ? ' · 飞书 ' + b.account : '')
    const controls = el('nav', 'segments fill')
    controls.setAttribute('aria-label', '工作台视图')
    for (const [id, label] of Object.entries(tabs)) {
      const count = b.rows.filter(row => row.groups[id]).length + (id === 'work'
        ? remaining(b).length + (b.work?.rows?.filter(row => !row.closed || row.attention).length || 0) : 0)
      const tab = button(label, '', () => {
        state.tab = id
        state.query = ''
        state.searching = false
        heading()
        renderList()
        list.scrollTop = 0
      }, label, id !== 'version' && count > 0 && el('em', '', count))
      const partial = !b.scope || b.tablesComplete === false || b.warnings.length
      tab.title = label + ' · ' + (partial ? (count ? '已读范围 ' + count : '读取不完整') : count)
      tab.setAttribute('aria-pressed', String(id === state.tab))
      controls.append(tab)
    }
    const toggle = glyph('搜索事项', 'search', () => {
      state.searching = !state.searching
      state.query = ''
      heading()
      renderList()
      top.querySelector('input')?.focus()
    })
    toggle.setAttribute('aria-expanded', String(state.searching))
    sync.node.before(info)
    top.append(el('div', 'tabs', controls, toggle))
    if (state.searching) {
      const field = el('input')
      field.type = 'search'
      field.placeholder = '在当前视图搜索标题、编号、负责人'
      field.setAttribute('aria-label', '搜索标题、编号、负责人')
      field.value = state.query
      field.oninput = () => { state.query = field.value; renderList(); list.scrollTop = 0 }
      field.onkeydown = e => { if (e.key === 'Escape') toggle.click() }
      top.append(field)
    }
  }

  function render() {
    state.page = 'desk'
    heading()
    renderList()
    renderComposer()
  }

  function renderList() {
    const b = state.board, tab = state.tab
    list.replaceChildren()
    if (!b) {
      if (state.loading) {
        const progress = el('div', 'placeholder', Array.from({ length: 5 }, () => el('i')))
        progress.setAttribute('aria-hidden', 'true')
        list.append(progress)
      } else list.append(el('p', 'empty', '请刷新或切换项目。'))
      return
    }
    const welcome = library.introduction()
    if (welcome) list.append(welcome)
    if (b.warnings.length) {
      const alerts = el('details', 'start warn', el('summary', '', '有 ' + b.warnings.length + ' 项未读全，查看原因'),
        b.warnings.map(w => el('p', 'hint', w)))
      alerts.open = !b.scope && !welcome
      list.append(alerts)
    }
    const query = state.query.trim().toLowerCase()
    const rows = b.rows.filter(r => r.groups[tab] && [r.title, r.ref, r.owner, r.by, r.role, r.state, r.kind].join(' ').toLowerCase().includes(query))
    const jobs = tab === 'work' ? remaining(b).filter(s => s.toLowerCase().includes(query)) : []
    if (tab === 'mine' && !query) work.notice(list)
    const incompleteVersion = tab === 'version' && (!b.scope || b.tablesComplete === false)
    if (tab === 'version') list.append(incompleteVersion
      ? el('p', 'hint', '未读到完整的飞书版本数据，暂不统计验收进度。')
      : versionSummary(b.rows.filter(r => r.groups.version)))
    if (tab === 'sent' || tab === 'work' || !b.rows.length && b.scope) {
      const send = tab === 'sent'
      const btn = button(send ? '交给同事' : '交给 Hive', 'primary', () => composerForm(send ? 'assign' : 'chat'),
        icon('add'), send ? '交给同事' : '交给 Hive')
      btn.disabled = state.stale || send && !b.tables.includes('待办')
      list.append(btn)
    }
    const records = tab === 'work' && work.renderList(list, query)
    if (jobs.length) list.append(group('本机 CLI 任务', jobs.map(line => {
      const name = line.match(/^([a-z0-9]+(?:-[a-z0-9]+)*)\s+→/)?.[1]
      const waiting = b.config?.waiting?.find(task => task.name === name)
      return el('div', 'job', waiting ? prefs.waiting(waiting, switchForm) : el('p', '', line),
        name && !state.stale && taskTools(null, name))
    })))
    const names = new Set(rows.map(r => r.groups[tab]))
    for (const name of new Set([...priorities[tab], ...names])) {
      if (names.has(name)) list.append(group(name, rows.filter(r => r.groups[tab] === name).map(rowView), Boolean(query)))
    }
    if (!jobs.length && !rows.length && !welcome && !records && !incompleteVersion && !(tab === 'work' && b.work?.warnings.length)) {
      const empty = { mine: '暂时没有等你处理的事', work: '暂时没有进行中的工作', sent: '暂无未完成的交办', version: '暂无本版记录' }
      list.append(el('p', 'empty', query ? '没有匹配的事项' : b.warnings.length ? '当前已读范围内没有记录' : empty[tab]))
    }
  }

  function group(name, items, force) {
    const key = state.tab + '/' + name
    const body = el('div', '', items)
    const section = el('section', 'group')
    const heading = button(name, 'group-name', () => {
      if (body.hidden) folded.delete(key)
      else folded.add(key)
      showGroup(!body.hidden)
    })
    function showGroup(hide) {
      body.hidden = hide
      heading.setAttribute('aria-expanded', String(!hide))
      heading.replaceChildren(name, el('small', '', items.length), el('span', 'fill'), icon(hide ? 'down' : 'up'))
    }
    showGroup(!force && folded.has(key))
    section.append(el('h2', '', heading), body)
    return section
  }

  function versionSummary(rows) {
    const needs = rows.filter(r => r.kind === '需求' && r.state !== '不做')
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

  function rowView(row) {
    const item = el('article', 'item')
    const status = row.note || row.state
    const tone = row.late || ['重开', '阻塞', '验收未过'].includes(row.state) ? 'bad'
      : row.note || row.due === state.board.today ? 'warn' : ['已验收', '已修', '已完成'].includes(row.state) ? 'good' : 'muted'
    const meta = [row.kind, row.ref, row.owner || (row.kind === '沟通' ? '全体' : '未分配'),
      row.role && row.role !== '负责人' && '轮到' + row.role].filter(Boolean).join(' · ')
    const side = el('div', 'side ' + tone, el('span', 'cut', status),
      row.due && el('span', 'cut', (row.late ? '逾期 ' : '') + row.due.slice(5)))
    side.title = [row.state, row.note, row.due].filter(Boolean).join(' · ')
    const line = button([row.ref, row.title].join(' '), 'summary', expand,
      el('div', 'fill', el('span', 'title', row.title), el('small', 'cut', duty.marker(row), meta)), side)
    line.setAttribute('aria-expanded', 'false')
    const body = el('div', 'details')
    item.append(line)
    let loaded = false
    async function expand() {
      const open = item.classList.toggle('open')
      line.setAttribute('aria-expanded', String(open))
      if (!open) return body.remove()
      item.append(body)
      if (!loaded) {
        body.replaceChildren(el('p', 'muted', '正在打开原单…'))
        try {
          const { fields } = await request('detail', { row: row.key })
          const facts = el('dl')
          for (const [key, value] of [['状态', row.state], ['提出人', row.by], ...fields]) {
            if (!value) continue
            const content = el('dd', value.length > 16 ? 'long' : '')
            for (const text of value.split(/(https:\/\/[^\s<>「」。，、）]+)/gu)) {
              content.append(text.startsWith('https://') ? external(text, text) : text)
            }
            facts.append(el('dt', '', key === '进度' ? '进度记录' : key), content)
          }
          body.replaceChildren(duty.marker(row, true), facts, rowTools(row))
          loaded = true
        } catch (error) { body.replaceChildren(el('p', 'warn', error.message), external('查看原单', row.url)) }
      }
      if (open && item.isConnected && item.getBoundingClientRect().bottom > list.getBoundingClientRect().bottom) {
        item.scrollIntoView({ block: item.offsetHeight > list.clientHeight ? 'start' : 'nearest' })
      }
    }
    return item
  }

  function show(content) {
    dialog.replaceChildren(content)
    const heading = dialog.querySelector('h2')
    if (heading) heading.id = 'form-title'
    dialog.showModal()
  }
  dialog.oncancel = event => { if (state.busy) event.preventDefault() }

  function field(form, label, input) {
    input.setAttribute('aria-label', label)
    form.append(el('label', '', label, input))
    return input
  }
  function textField(form, label, key, hint, text = '', max = 2000) {
    const node = el('textarea')
    node.rows = 3
    node.name = key
    node.required = true
    node.maxLength = max
    node.placeholder = hint
    node.value = text
    return field(form, label, node)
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
  function finish(form, action, { row, launch = false, submit, draft, preset } = {}) {
    const b = state.board
    const session = launch && launchOptions(form, action, preset)
    if (launch) {
      form.append(el('p', 'hint', '在 ' + state.project.name + ' · ' + (state.project.branch || '当前工作区') + ' 打开新对话，马上开始。'))
    } else {
      form.append(el('p', 'hint', '以 ' + (b.account || b.actor) + ' 的飞书身份写入 ' + state.project.name + '。'))
    }
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    error.hidden = true
    const ok = el('button', 'primary', submit || (launch ? '开始' : '确认写入'))
    ok.type = 'submit'
    const cancel = button('取消', 'secondary', () => dialog.close())
    form.append(error, el('div', 'tools finish', cancel, ok))
    form.onsubmit = async e => {
      e.preventDefault()
      if (state.busy || state.stale) return
      const body = Object.fromEntries(new FormData(form))
      for (const node of form.querySelectorAll('textarea')) {
        if (node.required && !node.value.trim() || node.value.length > node.maxLength) {
          node.focus()
          error.hidden = false
          error.textContent = node.value.trim() ? '最多填写 ' + node.maxLength + ' 字。' : '请填写' + node.getAttribute('aria-label') + '。'
          return
        }
      }
      for (const name of ['agent', 'model', 'effort', 'role-model']) delete body[name]
      busy(true)
      const original = ok.textContent
      ok.textContent = launch ? '正在打开…' : '正在核对…'
      for (const input of form.querySelectorAll('textarea,select,input')) input.disabled = true
      let reply
      try {
        reply = await request(launch ? 'launch' : 'write', { confirm: true, row: row?.key || '', action, ...(launch ? session() : {}), form: body })
      } catch (reason) {
        busy(false)
        error.hidden = false
        error.textContent = reason.message || '未确认结果，请先核对原单。'
        for (const input of form.querySelectorAll('textarea,select,input')) input.disabled = false
        if (launch && (!reason.sure || reason.message.includes('已有委托'))) {
          dialog.onclose = () => { dialog.onclose = null; work.load() }
        }
        if (launch && reason.sure) {
          if (reason.review) {
            form.querySelector('input[name="review"]')?.parentElement.remove()
            const confirmation = work.checked('已核对上述工作和在途结果，确认本次不会重复办理')
            Object.assign(confirmation.querySelector('input'), { name: 'review', value: reason.review, required: true })
            error.after(confirmation)
            confirmation.querySelector('input').focus()
          }
          ok.textContent = original
        } else if (launch) {
          // It may have opened. Keep the words here to copy, but do not open a second one.
          ok.remove()
          cancel.textContent = '关闭'
        } else {
          // The worker has consumed the old snapshot. Leave the text available for review.
          state.stale = true
          ok.type = 'button'
          ok.textContent = '刷新核对'
          ok.onclick = () => { dialog.close(); refresh() }
          cancel.textContent = '关闭'
          dialog.onclose = () => {
            dialog.onclose = null
            if (!state.busy) {
              tell('请刷新核对原单后再操作。', 'warn')
              render()
            }
          }
        }
        return
      }
      busy(false)
      dialog.close()
      if (draft) {
        drafts.delete(state.project.key)
        renderComposer()
      }
      if (launch && reply.tracked) await work.load(reply.message + ' 可在「进行中」查看。')
      else if (launch) tell(reply.message, 'good')
      else await refresh(false, reply.message)
    }
    show(form)
  }

  // 改成这个状态意味着什么 · 要写的那句。同一个词在不同的表里意思不同，先找带类型的。
  const states = {
    已确认: ['需求认下了，可以开工。'],
    进行中: ['正在做。'],
    '需求//进行中': ['已经在做了。只改状态，不会启动 Hive 开发。'],
    '需求/进行中/已确认': ['放回去，还没开始。'],
    '待办/待确认/进行中': ['退回去接着做。', '哪里没过，还差什么'],
    阻塞: ['卡住了，暂时做不下去。', '卡在哪，还差什么'],
    '需求//已验收': ['你自己看过、确认做成了再选，不再走测试。', '做成了什么，在哪里看'],
    '需求/待验收/已验收': ['测试已过，你确认做成了。'],
    验收未过: ['没做成，退回去接着改。', '哪里没过，还差什么'],
    不做: ['以后也不做。', '为什么不做'],
    待办: ['放回去，还没开始。'],
    '待办//待确认': ['做完了，请提出人确认。', '交付了什么，结果在哪里'],
    已完成: ['做完了，这条待办结束。', '做成了什么，结果在哪里'],
    已取消: ['不用做了，这条待办结束。', '为什么取消'],
    已排: ['已经安排人修，不会启动修复。'],
    待验收: ['修好了，等复测。'],
    重开: ['复测没过，退回去接着修。', '看到了什么'],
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
  function relabel(node, label) {
    node.parentElement.firstChild.data = label
    node.setAttribute('aria-label', label)
  }
  function stateForm(row) {
    const form = sheet(labels.state, [row.ref, row.title].join(' '))
    const hint = el('p', 'hint')
    form.append(pick('状态', 'state', row.states.map(s => [s, s === row.state ? s + '（现在）' : s]), row.state, choose), hint)
    const text = textField(form, '', 'text', '写入原单…', '', 1000)
    const due = row.dated && dateField(form, row.due)
    if (due) relabel(due, row.dated)
    function choose(state) {
      const same = state === row.state
      const [what, ask] = same ? ['状态不变。可以补一句说明' + (row.dated ? '，或改' + row.dated.replace('日期', '') + '日期' : '') + '。']
        : states[[row.kind, row.state, state].join('/')] || states[row.kind + '//' + state] || states[state] || ['']
      let more = ''
      if (row.kind === '需求') {
        if (same && state === '已确认' && !row.states.includes('进行中')) more = '要改成「进行中」，先在原单写好验收场景。'
        if (same && state === '待确认' && !row.states.includes('已确认')) more = '要改成「已确认」，先在原单写好验收场景。'
        if (state === '不做') more = (row.actions.includes('later') ? '只是这版不做，用「换版本」。' : '') + blocks(row)
      }
      hint.textContent = what + more
      text.required = row.must.includes(state)
      relabel(text, text.required ? ask || '说明' : '说明（可不填）')
      if (due) due.parentElement.hidden = ['已验收', '不做', '已完成', '已取消'].includes(state)
    }
    choose(row.state)
    finish(form, 'state', { row, submit: '确认写入' })
  }
  function laterForm(row) {
    const form = sheet(labels.later, [row.ref, row.title].join(' '))
    const { version, later } = state.board
    form.append(el('p', 'hint', '现在排在本版 ' + version + '。换走后本版不再列出，状态不变。' + blocks(row)),
      pick('换到', 'version', later.map(v => [v, v]), later[0]))
    textField(form, '为什么换', 'text', '写入原单…', '', 1000)
    finish(form, 'later', { row, submit: '确认写入' })
  }

  function rowTools(row) {
    const bar = el('div', 'tools')
    const controls = el('div', 'flex record-tools')
    const shortcuts = el('div', 'flex shortcuts')
    const symbols = { nudge: 'bell', note: 'note', inspect: 'activity' }
    if (!state.stale) {
      const claim = work.linked(row)
      if (claim) bar.append(button('查看已有委托', 'link', () => work.open(claim), icon('activity'), claim.status + ' · 看交接单'))
      if (row.intents.includes('discuss')) bar.append(taskTools(row))
      for (const action of [...row.actions, ...row.intents]) {
        if (action === 'discuss' || action === 'handle') continue
        const launch = row.intents.includes(action)
        if (claim && launch && action !== 'inspect') continue
        const go = () => actionForm(action, row, launch)
        if (symbols[action]) shortcuts.append(glyph(labels[action], symbols[action], go))
        else {
          const cls = launch ? 'link' : ['return', 'state', 'later'].includes(action) ? 'secondary' : 'primary'
          controls.append(button(labels[action], cls, go))
        }
      }
    }
    shortcuts.append(external('查看原单', row.url, true))
    controls.append(shortcuts)
    bar.append(controls)
    return bar
  }

  function taskTools(row, task) {
    const buttons = el('div', 'flex task-tools')
    for (const action of ['discuss', 'handle']) {
      if (row && (!row.intents.includes(action) || action === 'handle' && work.linked(row))) continue
      buttons.append(button(labels[action], 'secondary fill', () => taskForm(action, row, task),
        icon(action === 'handle' ? 'list' : 'chat'), labels[action]))
    }
    return buttons
  }

  function taskForm(action, row, task) {
    const form = sheet(labels[action], row ? [row.ref, row.title].join(' ') : task)
    const delegate = action === 'handle'
    if (delegate) {
      const scope = {
        work: '助理会办理这条任务中归你的部分，必要时协调团队、修改相关文件或更新飞书进展。',
        follow: '助理会跟进进度、查明卡点，准备材料或回复草稿。保留原负责人和原单状态。',
        review: '助理会核对交付、列出缺口和建议，留给你决定。不会重开任务或代你签收。',
        local: '助理会查看已有进度，在原任务授权内处理卡点，不另起任务。'
      }
      form.append(el('p', '', scope[task ? 'local' : row.handling]),
        el('p', 'hint', '只授权这一条。对外发送、合并、发布或超出授权前先问你。'))
      textField(form, '交办说明（可选）', 'text', '例如，先整理交付清单，缺的材料列给我。').required = false
    } else {
      form.append(el('p', '', (row ? 'AI 会先读这条原单' : 'AI 会先看这条任务的进度') +
        '，帮你比较方案和风险。只讨论，等你决定后再行动。'))
      textField(form, '想讨论什么（可选）', 'text', '留空让 AI 先分析，或写下你拿不准的地方…').required = false
    }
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
    const form = sheet(labels[action], [row.ref, row.title].join(' '))
    const hints = {
      start: '把这条待办改为进行中。不会启动开发。',
      accept: row.kind === '待办' ? '核对交付结果后，确认这条待办已完成。' : '核对验收场景和实际证据后，记录本人验收通过。',
      confirm: '认下需求，状态改为已确认。不会启动开发。',
      close: '关闭这条沟通，原来的内容和回复保留。',
      nudge: '在飞书沟通表给 ' + row.owner + ' 记一条催办，提醒对方更新原单。',
      inspect: '助理读原单，说清做到哪、卡在哪、下一步归谁。不改文件、不写表、不派工。',
      explore: '交给产品经理。从这条原单开始梳理材料，定下一步。',
      test: '交给测试负责人，只复测，不修复。',
      develop: '交给产品经理。它先读原单，跟你确认做成什么样，再安排开发。可能修改代码和更新原单。',
      fix: '交给产品经理，只修这一条。可能修改代码和更新原单。'
    }
    if (hints[action]) form.append(el('p', '', hints[action]))
    if (['fix', 'develop'].includes(action) && (row.linked || ['重开', '验收未过'].includes(row.state))) {
      form.append(work.checked('已核实已有任务和其他机器的执行情况，确认需要新一轮'))
    }
    if (launch && ['develop', 'fix', 'test'].includes(action)) {
      const caution = environment.before(action === 'test' ? 'qa' : 'develop')
      if (caution) form.append(caution)
    }
    if (launch && action !== 'inspect') form.append(el('p', 'hint', '交办后可在「进行中」查交接单。同一原单未交回前不会再次派工。'))
    const fields = { deliver: '交付了什么，结果在哪里', return: '哪里没过，还差什么', note: '追加备注', reply: '回复内容' }
    if (fields[action]) textField(form, fields[action], 'text', '写入原单…', '', ['return', 'note'].includes(action) ? 1000 : 2000)
    finish(form, action, { row, launch, submit: launch ? '开始' : labels[action] })
  }

  function currentDraft() {
    const key = state.project.key
    if (!drafts.has(key)) drafts.set(key, { text: '', kind: '', fields: {} })
    return drafts.get(key)
  }
  function composerForm(mode) {
    const b = state.board, d = currentDraft()
    const action = mode === 'assign' ? 'todo' : mode
    const launch = action === 'chat'
    const assigned = mode === 'assign' || action === 'question'
    const defaults = d.fields[mode] || {}
    const form = sheet(mode === 'assign' ? '交给同事' : labels[action], {
      chat: '通过项目的 Hive 入口交办或讨论。',
      todo: '保存到飞书待办，负责人可在自己的工作台接手。',
      idea: '关联一条链路，放入需求池等待确认。',
      bug: '登记为新 Bug，处理去向留空，不自动修复。',
      question: '在飞书沟通表给同事留一个问题。'
    }[action])
    const text = textField(form, launch ? '给 Hive 的话' : action === 'question' ? '问题' : '原话',
      'text', launch ? '例如，讨论本版还有哪些风险' : '简单说一下…', d.text, action === 'bug' ? 200 : 2000)
    if (action === 'todo' || action === 'question') {
      const choices = b.members.filter(n => !assigned || n.toLowerCase() !== b.actor.toLowerCase())
      const options = choices.map(n => [n, n === b.actor ? n + '（我）' : n])
      if (assigned) options.unshift(['', '选择同事'])
      field(form, action === 'todo' ? '负责人' : '给谁', select('owner', options, defaults.owner || (assigned ? '' : b.actor))).required = true
    }
    if (action === 'todo') {
      textField(form, '期望交付', 'expected', '例如，一份标出改动和原因的方案', defaults.expected, 500).rows = 2
      dateField(form, defaults.due)
    }
    if (action === 'bug' || action === 'todo') {
      field(form, action === 'bug' ? '严重度' : '优先级', select('priority', ['高', '中', '低'], defaults.priority || '中'))
    }
    if (action === 'idea') {
      const options = b.chains.map(([id, name]) => [id, id + ' · ' + name])
      options.unshift(['', b.chains.length ? '选择项目链路' : '请先在项目里建立链路'])
      field(form, '关联链路', select('chain', options, defaults.chain || '')).required = true
    }
    form.oninput = () => {
      d.text = text.value
      d.fields[mode] = Object.fromEntries(new FormData(form))
      renderComposer()
    }
    if (launch) form.append(el('p', 'hint', '自由交办没有固定原单，不能自动防重。多步工作由主接单人登记。'))
    finish(form, action, { launch, draft: d, submit: launch ? '开始' : mode === 'assign' ? '确认交办' : '写入飞书' })
    if (text.value) form.querySelector('select, textarea[name=expected]')?.focus()
  }

  function renderComposer() {
    footer.replaceChildren()
    const b = state.board
    if (!b) return
    const draft = currentDraft()
    const enabled = { idea: b.tables.includes('需求池') && b.tables.includes('链路') && b.tables.includes('版本'),
      todo: b.tables.includes('待办'), bug: b.tables.includes('Bug与优化'), question: b.tables.includes('沟通') }
    if (draft.kind && !enabled[draft.kind]) draft.kind = ''
    const input = el('textarea', 'fill')
    input.rows = 1
    input.maxLength = 2000
    input.setAttribute('aria-label', '工作台输入框')
    input.value = draft.text
    input.placeholder = draft.kind ? labels[draft.kind] + '，写下原话…' : '交给 Hive，或记到飞书…'
    const kinds = el('div', 'kinds fill')
    for (const kind of ['idea', 'todo', 'bug', 'question']) {
      if (!enabled[kind]) continue
      const selected = draft.kind === kind
      const pick = button(labels[kind], 'pill' + (selected ? ' chosen' : ''), () => {
        draft.kind = selected ? '' : kind
        renderComposer()
        footer.querySelector('textarea').focus()
      })
      pick.setAttribute('aria-pressed', String(selected))
      kinds.append(pick)
    }
    const chat = glyph('新建 Hive 会话', 'newChat', () => composerForm('chat'))
    chat.disabled = state.stale
    const send = button('下一步', 'send', () => composerForm(draft.kind || 'chat'), icon('send'))
    footer.append(el('div', 'composer', input, el('div', 'tools', kinds, chat, send)))
    input.oninput = () => {
      draft.text = input.value
      send.disabled = state.stale || !draft.text.trim()
      input.style.height = 'auto'
      input.style.height = input.scrollHeight + 'px'
    }
    input.oninput()
    input.onkeydown = e => {
      if (e.key === 'Enter' && !e.isComposing && !e.shiftKey) {
        e.preventDefault()
        if (!state.busy && !send.disabled) send.click()
      }
    }
  }
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && state.page === 'settings' && !state.busy && !dialog.open && !e.target.matches('input, textarea, select')) closeSettings()
    if (e.key === '/' && !e.metaKey && !e.ctrlKey && !dialog.open && !e.target.matches('input, textarea, select') && state.board && state.page === 'desk') {
      e.preventDefault()
      if (!state.searching) top.querySelector('[aria-label="搜索事项"]')?.click()
      else top.querySelector('input')?.focus()
    }
  })
  library.discover(true)
})()
