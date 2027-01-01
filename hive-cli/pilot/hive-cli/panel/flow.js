// Panels only express intent. The worker chooses the checkout, tools, role settings and receipts.
window.hiveFlow = ({ state, notebook, el, button, icon, external, request, show, dialog, busy, tell, select, changed, refresh, linked, openDrafts, openWork, authorized, pendingWork, duty, discuss, conversations }) => {
  const levels = [['1', 'L1 按指令办'], ['2', 'L2 先确认方案'], ['3', 'L3 自主交付']]
  const scope = ['', '只做你点名的动作。遇到新的取舍，交给你决定。',
    '先交方案。你确认分工和范围后，按方案推进。', '在约定范围内自行拆分和判断。你保留的决定仍需你答复。']
  const tools = { inspect: '巡视本机工作', file: '等文件并核对', timer: '等到指定时间', document: '整理交付文档' }
  const labels = { assistant: '项目助理', pm: '产品经理', 'project-manager': '项目经理', requirements: '需求分析师',
    researcher: '产品研究员', designer: '交互设计师', tester: '测试负责人', 'product-review': '产品评审员',
    documents: '文档管理员', manager: '探索与版本', human: '本人', optimizer: '复盘分析员', ...tools }
  const phase = { waiting: '等条件', ready: '待接手', reserved: '待接手', running: '在办', returned: '已交回', uncertain: '待核实', void: '已撤下' }
  const clock = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
  const when = date => date ? clock.format(new Date(date)) : ''
  const time = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  const checkTime = stamp => new Date(stamp).toDateString() === new Date().toDateString() ? time.format(stamp) : when(stamp)
  const who = key => labels[key] || key
  const drafts = new Map()
  const notes = window.hiveDrafts(state)
  const close = () => dialog.close()
  const hint = text => el('p', 'hint', text)
  const copy = (title, text) => {
    const out = el('textarea', 'work-paper')
    out.value = text
    out.readOnly = true
    out.setAttribute('aria-label', title)
    const status = hint('可能含本机路径，请核对后再分享。')
    const take = button('复制' + title, 'secondary', async () => {
      try { await navigator.clipboard.writeText(text); status.textContent = '已复制' }
      catch { out.focus(); out.select(); status.textContent = '已选中，请用系统快捷键复制。' }
    })
    return el('div', 'flow-grid', out, el('div', 'tools', take, status))
  }
  const name = (node, value) => { node.setAttribute('aria-label', value); return node }
  const input = (label, value = '', placeholder = '', length = 500, rows = 2) =>
    name(Object.assign(el('textarea'), { rows, placeholder, value, maxLength: length }), label)
  const field = (label, node) => el('label', 'flow-field', label, node)
  const box = (label, value) => el('label', 'flow-check', Object.assign(el('input'), { type: 'checkbox', checked: value }), label)
  const section = (title, ...children) => el('details', 'flow-fold', el('summary', '', title), el('div', 'flow-grid', children))
  const line = (key, text) => text && el('div', 'flow-fact', el('span', 'muted', key), el('span', '', text))
  const title = (text, action) => el('div', 'flex flow-title', el('h2', 'fill', text), action,
    button('关闭', 'link', close))
  function display(body) {
    show(body)
    dialog.scrollTop = 0
  }
  function reporter() {
    const node = el('p', 'error')
    node.setAttribute('role', 'alert')
    async function run(callback) {
      if (state.busy) return
      busy(true)
      try {
        node.replaceChildren()
        await callback()
      } catch (e) {
        if (!node.isConnected) return tell(e.message, 'warn')
        node.textContent = e.message
        node.scrollIntoView({ block: 'nearest' })
      } finally { busy(false) }
    }
    return { node, run }
  }
  const policy = () => state.board?.flowPolicy || { level: 1, paused: false, discovery: false }
  const assistant = window.hiveAssistant({ state, el, button, icon, select, request, duty, levels, scope, changed, display, close, hint, field, box, reporter, input })
  const settings = cls => button('值守与授权', cls, duty.settings, el('span', 'fill', '值守与授权'), el('small', '', assistant.grade(policy())))
  const { configure, templates } = assistant

  // Reuse the existing account-scoped board. Findings have no life or permissions of their own.
  function finding(row) {
    const seen = row.filed || row.groups
    if (!seen || !row.intents?.includes('handle') || row.linked || !seen.sent && !seen.mine && !seen.version) return ''
    if (['待补交付', '受阻和退回'].includes(seen.mine) || seen.sent === '待补交付') return seen.mine || seen.sent
    if (row.late || seen.sent === '逾期') return '已逾期'
    const days = date => (Date.parse(date) - Date.parse(state.board.today)) / 86400000
    if (row.due && [0, 1].includes(days(row.due)) && (seen.sent || seen.mine)) return days(row.due) ? '明天到期' : '今天到期'
    if (seen.sent === '等对方回复' && days(row.since) <= -2) return '提问已满两天'
    return ''
  }
  async function patrol() {
    const success = await refresh()
    const board = state.board
    if (!board || state.stale) return
    const pending = new Map(pendingWork().map(item => [item.id, item]))
    const hits = board.rows.filter(finding).map(row => ({ row, item: linked(row) }))
    const covered = new Set(hits.map(h => h.item?.id))
    const attention = [...pending.values()].filter(s => !covered.has(s.id))
    const intro = success && board.scope ? '刚刚核对了当前账号的原单和本机交件。' :
      board.scope ? '未读到完整的新记录，以下沿用上次结果。' : '只核对本机工作，飞书原单尚未接入或读取失败。'
    const body = el('div', 'form flow', title('巡视结果'), hint(intro + '这里只读，不催办、不启动会话。'))
    if (attention.length) body.append(el('strong', '', '本机待核对 · ' + attention.length))
    for (const item of attention) body.append(button('查看进展 · ' + item.title, 'flow-hit',
      () => { close(); return openWork(item) }, el('span', 'fill', item.title), el('small', 'warn', item.status)))
    if (hits.length) body.append(el('strong', '', '原单需关注 · ' + hits.length))
    for (const { row, item } of hits) {
      const next = pending.get(item?.id)
      const action = item ? button('查看已有委托', 'link', () => { close(); return openWork(item) }) :
        button('交给助理', 'secondary', () => create({ row }))
      body.append(el('div', 'flow-box flow-grid',
        el('div', 'flex', el('strong', 'fill', row.ref), el('span', 'warn', [finding(row), next?.status].filter(Boolean).join(' · '))), el('p', '', row.title),
        el('div', 'tools', el('span', 'hint fill', [row.owner, row.due, row.chased && '已催过'].filter(Boolean).join(' · ')), action)))
    }
    if (!hits.length && !attention.length) body.append(hint('已读范围内暂时没有需要额外跟进的事项。'))
    body.append(el('div', 'tools finish', settings('link'), button('返回列表', 'secondary', close)))
    display(body)
  }

  // A step inherits its Work. Only show the extra parameters required by the selected tool.
  function editor(roles, initial = [], questions = []) {
    const steps = el('div', 'flow-grid')
    const asks = el('div', 'flow-grid')
    const roster = roles.map(r => [r.card, r.label])
    const choices = [['', '沿用负责交回的岗位'], ...roster, ...Object.entries(tools).map(([key, label]) => ['tool.' + key, '工具 · ' + label])]
    const rows = state.board.work?.rows || []
    const taken = new Set(rows.filter(r => r.flow && !r.closed).flatMap(r => r.records || []))
    const receipts = rows.flatMap(r => r.receipts || [])
    for (const row of [...rows, ...receipts]) {
      if (row.flow || row.staged || taken.has(row.id) || row.phase === 'dropped' ||
          row.closed && !row.id.startsWith('test:') && !receipts.includes(row)) continue
      choices.push(['record.' + row.id, '等原执行 · ' + row.title.slice(0, 52)])
    }
    for (const s of initial) {
      if (s.record && !choices.some(([value]) => value === 'record.' + s.record)) {
        choices.push(['record.' + s.record, '核对原执行 · ' + s.record])
      }
    }
    const nodes = [], queue = []
    let next = 0
    function rebuild() {
      for (const [index, row] of nodes.entries()) {
        row.number.textContent = '第 ' + (index + 1) + ' 步'
        row.independent.hidden = !index || index === nodes.length - 1
      }
      for (const q of queue) {
        const selected = q.before.value
        q.before.replaceChildren()
        for (const [i, row] of nodes.entries()) q.before.add(new Option('第 ' + (i+1) + ' 步前需要答案', row.id))
        if (!nodes.length) q.before.add(new Option('开始前需要答案', 'first'))
        if (nodes.some(r => r.id === selected)) q.before.value = selected
      }
    }
    const remove = (array, row) => {
      row.body.remove()
      array.splice(array.indexOf(row), 1)
      rebuild()
    }
    function add(s = {}) {
      const number = el('strong')
      let id = s.id
      if (!id) do { id = 'step-' + (++next) } while (nodes.some(row => row.id === id))
      const goal = input('步骤目标', s.inherit?.includes('goal') ? '' : s.goal || '', '省略时沿用委托目标', 1600, 2)
      const inside = el('div', 'flow-grid')
      const independent = box('不等前一步，可独立开始', !!s.requires && !s.requires.some(k => initial.some(row => row.id === k)))
      const selected = s.record ? 'record.' + s.record : s.kind === 'tool' ? 'tool.' + s.target : s.inherit?.includes('target') ? '' : s.target || ''
      const target = select('执行岗位或工具', choices, selected, extra)
      if (selected && target.value !== selected) {
        target.add(new Option('原岗位不可用 · ' + who(selected), selected, true, true))
      }
      const ref = input('项目内文件', s.path || '', '如 docs/research.md', 320, 1)
      const at = name(Object.assign(el('input'), { type: 'datetime-local' }), '等待时间')
      if (s.at) {
        const date = new Date(s.at)
        at.value = new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
      }
      function extra() {
        const kind = target.value
        if (kind.startsWith('record.')) return inside.replaceChildren(hint('只跟进原编号 ' + kind.slice(7) + '，不重新开工。'))
        inside.replaceChildren(kind === 'tool.file' ? field('项目内文件', ref) : kind === 'tool.timer' ? field('本机时间', at)
          : kind === 'tool.document' ? hint('汇总已有交件，写入本机 Markdown，并核对读回内容。')
            : kind === 'tool.inspect' ? hint('只读本机工作记录，列出待核实项。') : field('本步交件', goal))
      }
      extra()
      const row = { id, number, independent, target, goal, ref, at, original: s }
      row.body = el('div', 'flow-editor', el('div', 'flex', el('div', 'fill', number), button('移除步骤', 'link',
        () => remove(nodes, row), '移除')), target, inside, independent)
      nodes.push(row)
      steps.append(row.body)
      rebuild()
      return row
    }
    function question(q = {}) {
      const text = input('提前要问的问题', q.goal, '例：材料不齐时，先交已有结论吗？', 600)
      const suggestion = input('建议做法', q.suggestion, '建议做法，可留空', 400, 1)
      const before = select('什么时候需要答案', [], '')
      const options = input('可选答复', (q.options || []).join('\n'), '每行一项，最多 5 项。不填也能自由回答。', 904)
      const values = section('给出可选答复', options)
      const row = { text, suggestion, options, before, original: q }
      row.body = el('div', 'flow-editor', el('div', 'flex', el('strong', 'fill', '需要决定'), button('移除问题', 'link',
        () => remove(queue, row), '移除')), text, suggestion, values, before)
      queue.push(row)
      asks.append(row.body)
      rebuild()
      if (q.before?.length) before.value = q.before[0]
      return row
    }
    for (const item of initial) add(item)
    for (const q of questions) question(q)
    const addStep = button('添加步骤', 'link', () => {
      const row = add()
      row.target.focus()
    }, icon('add'), '添加步骤')
    const addQuestion = button('提前提问', 'link', () => question().text.focus(), icon('add'), '提前提问')
    const body = el('div', 'flow-grid', hint('默认按顺序交接。最后一步汇总全部交件。'), steps, asks,
      el('div', 'tools', addStep, addQuestion))
    function value(saveOnly = false) {
      const steps = nodes.map(({ target, goal, ref, at, independent, id, original }) => {
        const item = { id, inputs: original.inputs || [] }
        if (target.value) item.target = target.value
        if (original.doneWhen && !original.inherit?.includes('doneWhen')) item.doneWhen = original.doneWhen
        if (target.value.startsWith('record.')) {
          item.kind = 'record'
          item.record = target.value.slice(7)
          const source = [...rows, ...receipts].find(r => r.id === item.record)
          item.cycle = source?.cycle || source?.rev?.split('.')[0] || original.cycle || ''
          delete item.target
        } else if (target.value.startsWith('tool.')) {
          item.kind = 'tool'
          item.target = target.value.slice(5)
          if (item.target === 'file') item.path = ref.value.trim()
          if (item.target === 'timer') {
            if (!at.value && !saveOnly) throw new Error('请选择等待时间。')
            if (at.value) item.at = new Date(at.value).toISOString()
          }
        } else if (goal.value.trim()) item.goal = goal.value.trim()
        if (!independent.hidden && independent.firstChild.checked) item.requires = []
        else if (original.requires?.length) {
          const keys = original.requires.filter(r => nodes.some(n => n.id === r))
          if (keys.length) item.requires = keys
        }
        return item
      })
      const decisions = queue.map(({ text, suggestion, options, before, original }) => ({
        question: text.value.trim(), suggestion: suggestion.value.trim(),
        options: options.value.split('\n').map(s => s.trim()).filter(Boolean),
        ...(nodes.length && { before: original.before?.[0] === before.value
          ? original.before.filter(k => nodes.some(n => n.id === k)) : [before.value] }) }))
      return { steps, decisions }
    }
    return { body, value }
  }

  const handling = {
    work: ['办理我的部分', '仅处理你负责的部分，不改飞书原单。', '按原单完成我负责的部分，交回成果和核验结果。'],
    follow: ['只读跟进', '只读跟进，不代办、不改原单。', '核对进展，列出卡点和下一步建议。'],
    open: ['判断归属', '只读核对，不认领、不修改。', '说明影响范围，建议由谁处理。'],
    review: ['核对交付', '只读核对，不代签收。', '对照交付约定，列出证据和缺口。']
  }
  const canResume = chat => chat?.kind === '讨论' && !chat.unsure && chat.reach
  const fromNote = key => key?.startsWith('local:') && notebook.rows().find(r => r.key === key && !r.history) || undefined
  function matches(text) {
    const refs = new Set(text.toUpperCase().match(/(?:^|[^A-Z0-9])((?:DB-|DY-|NO\.|R-|#)\d+)(?!\d)/g)?.map(x => x.replace(/^[^A-Z#]/, '')))
    const title = text.trim().replace(/\s+/g, ' ')
    const same = r => title.length >= 4 && title === r.title?.trim().replace(/\s+/g, ' ')
    return {
      sources: [...state.board.rows.filter(r => r.intents?.includes('handle') && (refs.has(r.ref?.toUpperCase()) || same(r))),
        ...notebook.rows().filter(r => !r.history && (same(r) || text.toUpperCase().includes(r.ref)))],
      works: (state.board.work?.rows || []).filter(r => r.flow && !r.closed && (same(r) || text.toLowerCase().includes(r.id.toLowerCase())))
    }
  }
  function availableRecords() {
    const rows = state.board.work?.rows || []
    const taken = new Set(rows.filter(r => r.flow && !r.closed).flatMap(r => r.records || []))
    const entries = [...rows.filter(r => !r.closed || r.id.startsWith('test:')), ...rows.flatMap(r => r.receipts || [])]
    return entries.filter(r => !r.flow && !r.staged && !taken.has(r.id) && r.phase !== 'dropped')
  }
  function chooseSource(restore, onSource, onRecord, onChat) {
    const search = name(Object.assign(el('input'), { type: 'search', placeholder: '搜索编号或标题' }), '搜索已有事项')
    const items = el('div', 'source-picker')
    const records = availableRecords()
    const sources = state.board.rows.filter(r => !r.history && r.intents?.includes('handle'))
    const chats = conversations().filter(c => !c.unsure)
    const render = () => {
      items.replaceChildren()
      const match = (...words) => words.join(' ').toLowerCase().includes(search.value.trim().toLowerCase())
      const add = (heading, list) => {
        if (list.length) items.append(el('h3', 'section-label', heading), ...list)
      }
      add('飞书事项', sources.filter(r => match(r.ref, r.title, r.kind)).map(row => {
        const entry = linked(row)
        return assistant.entry(row.title, [row.ref, row.category || row.kind, entry ? '已有委托' : row.state].filter(Boolean).join(' · '),
          'need', () => entry ? openWork(entry) : onSource(row))
      }))
      add('本机事项', notebook.rows().filter(r => !r.history && match(r.ref, r.title, r.kind)).map(row => {
        const entry = linked(row)
        return assistant.entry(row.title, [row.ref, row.kind, entry ? '已有委托' : row.state].join(' · '),
          'file', () => entry ? openWork(entry) : onSource(row))
      }))
      add('最近讨论', chats.filter(c => match(c.title)).map(chat =>
        assistant.entry(chat.title, when(chat.at), 'question', () => onChat(chat))))
      add('接续已有任务', records.filter(r => match(r.title, r.id)).map(r =>
        assistant.entry(r.title, r.status || r.id, 'clock', () => onRecord(r))))
      if (!items.childElementCount) items.append(el('p', 'empty', '没有可带入的事项。'))
    }
    search.oninput = render
    render()
    display(el('div', 'form full-page', assistant.head('带入已有事项', restore), search, items))
    search.focus()
  }

  function saved(filter = () => true) {
    return notes.list().filter(d => filter(d.spec.goal, d.source?.ref, d.record?.title, d.discussion?.title))
  }
  function draftCard(draft) {
    return assistant.entry(draft.spec.goal, [draft.source?.ref, draft.record?.title, '未交办', when(draft.updated)].filter(Boolean).join(' · '),
      'pencil', () => create({ draft }))
  }
  async function create({ row, text, clean, role = 'assistant', standalone = false, material, record, discussion, draft } = {}) {
    const note = notes.open(draft)
    const prior = draft?.spec
    const originalRow = draft?.source && (draft.source.personal ? fromNote(draft.source.key) :
      state.board.rows.find(r => r.key === draft.source.key && r.intents?.includes('handle') && !r.history))
    const task = draft?.record && availableRecords().find(r => r.id === draft.record.id)
    if (draft) {
      row = draft.source
      record = draft.record
      discussion = draft.discussion
      text = prior.goal
      material = prior.materials.join('\n')
      role = prior.responsible
    }
    // A draft stores a short reference, not the current assignment. Match the
    // refreshed original (or receipt) before offering another handover.
    const active = (row && linked(originalRow || row)) || (record &&
      state.board.work?.rows.find(w => w.flow && !w.closed && w.records?.includes(record.id)))
    if (active && !draft) return openWork(active)
    const project = state.project.key
    busy(true)
    let options
    try { options = await request('flow-options', { templates: true }) }
    finally { busy(false) }
    if (state.project.key !== project) return
    const { roles, policy: current, templates = [] } = options
    if (!draft && !roles.some(r => r.card === role)) throw new Error('负责岗位未启用，请先核对岗位设置。')
    state.board.flowPolicy = current
    const form = el('form', 'flow full-page compose-work')
    const nonce = note.id
    const { node, run } = reporter()
    const owner = select('负责交回', roles.map(r => [r.card, r.label]), role)
    if (owner.value !== role) owner.add(new Option('原岗位不可用 · ' + role, role, true, true))
    const goal = input('委托目标', text || '', '例如，把下周演示的三个场景整理成一页清单。', 1600, 4)
    const due = name(Object.assign(el('input'), { type: 'date' }), '截止日期')
    const done = input('交付要求', prior?.doneWhen || '', '例：结论带出处，附一张窄屏截图', 600)
    const limits = input('范围和保留决定', prior?.boundaries || '', '例：只改布局。文案调整先问我', 600)
    const materials = input('材料引用', material || '', '资料、已有进度或讨论结论，每行一条', 2000)
    const artifact = box('最终交件必须附文件、截图或链接', !!prior?.requireArtifact)
    const extra = editor(roles, prior?.steps || (record && !templates.length ? [{ kind: 'record', record: record.id }] : []),
      prior?.decisions?.map(d => ({ ...d, goal: d.question })))
    const custom = section('编排步骤和问题', extra.body)
    const candidates = el('div', 'flow-grid')
    const issue = el('div', 'flow-grid')
    const changedSource = draft?.source && (active || !originalRow || originalRow.fingerprint !== draft.source.fingerprint)
    const changedTask = draft?.record && (active || !task || draft.record.cycle !== (task.cycle || task.rev?.split('.')[0]))
    const blocked = () => !!issue.childElementCount
    const origin = el('div', 'flow-grid')
    const templateOptions = el('div', 'flow-grid')
    const templateHint = hint('')
    const summary = el('div', 'flex terms')
    const attach = button('带入已有事项', 'link', pick, icon('clip'), '带入已有事项')
    const direct = section('需要直接操作飞书原单', hint('按原单权限单独确认。只带入你填写的目标，不带入其他编排。进展仍在 Work。'),
      button('填写要执行的操作', 'secondary', () => authorized(row, goal.value === initial ? '' : goal.value)))
    const available = notebook.memories().filter(r => !r.history)
    const memory = available.length ? select('引用项目记忆', [['', '引用项目记忆…'], ...available.map(r => [r.key, r.title])], '',
      key => key && run(async () => {
        memory.value = ''
        const { note } = await request('note-read', { noteId: key })
        if (note.closed || note.fingerprint !== available.find(r => r.key === key)?.fingerprint) throw new Error('记忆已修改或归档，请刷新后再选。')
        const value = [materials.value, note.body].filter(Boolean).join('\n')
        if (value.length > materials.maxLength) throw new Error('资料太长，请先精简后再引用。')
        materials.value = value
        materials.dispatchEvent(new Event('input', { bubbles: true }))
      })) : null
    const more = section('补充资料或要求', field('材料引用', materials), memory, field('交付要求', done), field('范围和保留决定', limits),
      field('截止日期', due), artifact, field('负责交回', owner), templateOptions, custom, direct)
    const currentTemplate = () => templates.find(t => t.id === method?.value)
    const editors = new Map()
    let method, how, mode, initial = '', review, considered
    let customized = !!draft
    const controls = el('div', 'flow-grid')
    const previousChat = () => conversations().find(c => canResume(c) && c.id === discussion?.id)
    function discussionLink(message = '') {
      const voice = previousChat()
      const label = voice ? '回到讨论' : '先跟助理讨论'
      controls.replaceChildren(button(label, 'link', () => run(async () => {
        const topic = row && goal.value === initial ? row.personal ? notebook.question(row) : '' : goal.value
        const chat = await discuss(topic, row, { keep: true, chat: previousChat() })
        if (chat) discussion = chat
        discussionLink('表单已保留。把讨论结论补到目标或材料里，确定后再交办。')
      }), icon('question'), label, icon('out')))
      if (message) controls.append(hint(message))
    }
    function resetReview() {
      if (!review) return
      review = undefined
      submitNow.replaceChildren('交给助理', icon('right'))
    }
    function showMethod() {
      const t = currentTemplate()
      if (!t) {
        templateHint.textContent = '按本次编排办理。若不填步骤，项目助理按目标和授权接手。'
        custom.hidden = false
        return
      }
      if (!editors.has(t.id)) editors.set(t.id, assistant.stepsEditor(t, roles))
      templateHint.textContent = t.intro
      const edit = section('本次步骤 · ' + t.steps.length + ' 步', editors.get(t.id).node)
      templateOptions.replaceChildren(field('办理模板', method), templateHint, edit)
      custom.hidden = true
    }
    function setMethod(key) {
      const allowed = templates.filter(t => record ? t.id === 'follow' : t.id !== 'follow' &&
        (!row || mode === 'work' || !['fix', 'feature'].includes(t.id)))
      const list = allowed.map(t => [t.id, t.name])
      if (!record) list.push(['', '自定义步骤与问题'])
      if (!allowed.length) {
        method = null
        templateOptions.replaceChildren()
        custom.hidden = false
        return
      }
      const selected = customized && list.some(([id]) => id === method?.value) ? method.value : key
      method = select('办理模板', list, selected, () => {
        customized = true
        templateOptions.replaceChildren(field('办理模板', method), templateHint)
        showMethod()
        if (!method.value) custom.open = true
      })
      templateOptions.replaceChildren(field('办理模板', method), templateHint)
      showMethod()
    }
    function setSource(s, r, chat, follow = false) {
      resetReview()
      issue.replaceChildren()
      candidates.replaceChildren()
      considered = undefined
      if (row && row !== s && due.value === row.due) due.value = ''
      row = s
      record = r
      discussion = chat
      discussionLink()
      origin.replaceChildren()
      direct.hidden = !row || !!row.personal
      how = undefined
      const access = handling[row?.handling] ? row.handling : 'follow'
      mode = follow ? 'follow' : access
      const original = row ? row.ref + ' · ' + row.title : record ? '跟进 · ' + record.title : discussion && !discussion.blank ? discussion.title : ''
      // Only replace a value filled by this form. A saved or typed goal can also match a chat title.
      if (!goal.value.trim() || goal.value === initial) {
        goal.value = original
        initial = original
      } else initial = ''
      if (row?.personal) {
        mode = 'work'
        const preview = section('查看将带入的内容')
        const picked = row
        preview.ontoggle = async () => {
          if (!preview.open || !preview.isConnected) return
          const content = preview.lastChild
          content.replaceChildren(hint('正在核对…'))
          try {
            const { note } = await request('note-read', { noteId: picked.key })
            if (note.closed || note.fingerprint !== picked.fingerprint) throw new Error('本机记录已变化，请刷新后重新关联。')
            content.replaceChildren(el('p', 'note-text', note.body), line('补充说明', note.context))
          } catch (e) { content.replaceChildren(el('p', 'warn', e.message)) }
        }
        origin.append(el('div', 'flow-block flow-grid', el('strong', '', original),
          hint('交办时复制本机记录和补充说明。之后修改原件不会改变委托。'), preview))
        if (row.due && !due.value) due.value = row.due
      } else if (row) {
        const note = hint(handling[mode][1])
        if (access !== 'follow') how = select('办理方式', [access, 'follow'].map(k => [k, handling[k][0]]), mode, key => {
          mode = key
          note.textContent = handling[key][1]
          setMethod('simple')
        })
        origin.append(el('div', 'flow-block flow-grid', el('strong', '', original), note))
        if (how) origin.append(field('办理方式', how))
        if (row.due && !due.value) due.value = row.due
      } else if (record) origin.append(hint('接续已有任务 · ' + record.title + '。只跟进原编号，不重复启动。'))
      if (discussion) {
        origin.append(hint('已带入讨论主题。会话正文不会自动读取，请把已定结论写进目标或材料。'))
      }
      const suggested = record ? 'follow' : row?.kind === 'Bug' && ['待验收', '待验证'].includes(row.state) ? 'test'
        : row?.kind === 'Bug' && mode === 'work' ? 'fix' : row?.kind === '调研' && mode === 'work' ? 'research' : 'simple'
      setMethod(suggested)
      attach.hidden = !!(row || record)
      if (attach.hidden) origin.append(button('移除关联', 'link', () => { setSource(null, null, discussion); update() }))
      else if (discussion) origin.append(button('移除讨论', 'link', () => { setSource(); update() }))
    }
    function pick() {
      const restore = () => { display(form); update() }
      chooseSource(restore, row => { setSource(row, null, discussion); restore() }, record => { setSource(null, record); restore() }, chat => {
        const source = fromNote(chat.about) || state.board.rows.find(r => r.workId && r.workId === chat.about && r.intents?.includes('handle'))
        const item = source && linked(source)
        if (item) return openWork(item)
        setSource(source, null, chat)
        restore()
      })
    }
    function confirmMatch() {
      if (row || standalone || record || considered === goal.value) return false
      const { sources, works } = matches(goal.value)
      if (!sources.length && !works.length) return false
      const choose = match => {
        if (match) setSource(match, null, discussion, true)
        considered = goal.value
        candidates.replaceChildren(hint(match ? '已选 ' + match.ref + (match.personal ? ' · 按交办时的版本办理。' : ' · 只读跟进。') : '独立交办，不关联原单。'),
          button('重选关联', 'link', () => {
            const text = goal.value
            setSource(null, null, discussion)
            goal.value = text
            update()
            confirmMatch()
          }))
        update()
      }
      candidates.replaceChildren(hint('发现相同编号或标题。请核对是否同一件事，当前填写的内容会保留。'))
      const existing = new Map(works.map(w => [w.id, w]))
      for (const match of sources) {
        const active = linked(match)
        if (active) existing.set(active.id, active)
        else {
          const action = (match.personal ? '关联本机事项 · ' : '关联并只读跟进 · ') + match.ref
          candidates.append(button(action, 'secondary', () => choose(match), action + ' ' + match.title))
        }
      }
      for (const w of existing.values()) candidates.append(button('查看已有委托 · ' + w.id, 'secondary', () => openWork(w),
        '查看已有委托 · ' + w.title))
      candidates.append(button('独立交办，不关联原单', 'link', () => choose(null)))
      candidates.scrollIntoView({ block: 'nearest' })
      return true
    }
    const submit = saveOnly => run(async () => {
      if (!goal.value.trim()) { goal.focus(); throw new Error('先写一句目标。') }
      if (!saveOnly && (blocked() || confirmMatch())) return
      if (draft) note.current()
      const spec = { goal: goal.value.trim(), responsible: owner.value,
        doneWhen: done.value.trim(), requireArtifact: artifact.firstChild.checked, due: due.value,
        boundaries: limits.value.trim(),
        materials: materials.value.split('\n').map(s => s.trim()).filter(Boolean) }
      const t = currentTemplate()
      if (t) {
        spec.template = t.id
        spec.templateVersion = t.version
        spec.custom = editors.get(t.id).value()
        if (record) spec.record = record.id
      } else Object.assign(spec, extra.value(saveOnly))
      if (saveOnly) {
        const source = row && { key: row.key, ref: row.ref, fingerprint: row.fingerprint, title: row.title,
          kind: row.kind, handling: row.handling, state: row.state, due: row.due,
          ...(row.personal && { personal: true, workRow: row.key }) }
        const ref = record && { id: record.id, title: record.title, cycle: record.cycle || record.rev?.split('.')[0] }
        await note.save({ spec, source, mode, record: ref, discussion: discussion && { id: discussion.id, title: discussion.title } })
        close()
        clean?.()
        return openDrafts('草稿已存到本机，尚未交办。')
      }
      if (!roles.some(r => r.card === owner.value)) throw new Error('请在补充资料或要求中选择可用的交回岗位。')
      Object.assign(spec, { level: current.level, acceptance: current.acceptance !== false })
      try {
        const reply = await request('flow-create', { confirm: true, spec, nonce, authorization: current.revision,
          ...(previousChat() && { discussion: discussion.id }),
          ...(review && { review }),
          ...(row?.personal ? { noteId: row.key, version: row.fingerprint } : row && { row: row.key, version: row.fingerprint, mode }) })
        close()
        clean?.()
        let message = current.paused ? '已登记，后台推进已暂停。' : '已交办 · ' + reply.item.id
        if (draft) {
          try { await note.save(null) }
          catch { message += '。草稿有变化，保留了新版本。' }
        }
        await changed(reply.item, message)
      } catch (error) {
        if (error.review) {
          review = error.review
          submitNow.textContent = '已核实，继续'
          error.message += ' 核实没有重复后再继续。'
        }
        throw error
      }
    })
    const submitNow = button('交给助理', 'primary fill', () => submit(false), '交给助理', icon('right'))
    const save = button('存草稿', 'secondary', () => submit(true))
    function update() {
      const t = currentTemplate()
      summary.replaceChildren(icon('user'), [assistant.grade(current), current.acceptance === false ? '交回即结束' : '我验收',
        t && t.id !== 'simple' && t.name, due.value && '截止 ' + due.value].filter(Boolean).join(' · '))
      save.disabled = !goal.value.trim()
      submitNow.disabled = save.disabled || blocked()
    }
    form.onsubmit = e => e.preventDefault()
    form.oninput = event => {
      if (templateOptions.contains(event.target)) customized = true
      resetReview()
      update()
    }
    templateOptions.addEventListener('click', e => {
      if (e.target.closest('.template-steps button')) customized = true
    })
    form.onchange = update
    goal.addEventListener('input', () => {
      initial = ''
      if (!row) { considered = undefined; candidates.replaceChildren() }
    })
    setSource(row, record, discussion, draft?.mode === 'follow')
    if (prior) {
      due.value = prior.due
      const originalTemplate = templates.find(t => t.id === prior.template)
      if (originalTemplate) {
        editors.set(originalTemplate.id, assistant.stepsEditor(originalTemplate, roles, prior.custom))
        if (originalTemplate.version !== prior.templateVersion) {
          origin.append(el('p', 'warn', '模板有更新，已保留草稿步骤。请核对本次步骤。'))
          more.open = true
        }
      }
      customized = false
      setMethod(prior.template || '')
      customized = true
      if (changedSource || changedTask) {
        issue.append(el('p', 'warn', active ? '已有委托。请核对进展，或移除关联。' :
          '原单或任务已变化。请核对后重新关联，或移除关联。'))
        direct.hidden = true
        if (active) issue.append(button('查看已有委托', 'link', () => openWork(active)))
        else if (originalRow) issue.append(button('重新关联 · ' + originalRow.ref, 'link', () => {
          setSource(originalRow, null, discussion, mode !== originalRow.handling)
          update()
        }))
      }
    }
    const head = assistant.head(draft ? '交办草稿' : row ? '交给助理' : '新建 Work')
    const n = saved().length
    const remove = button('删除草稿', 'link', () => {
      const undo = button('取消', 'link', () => options.replaceChildren(remove))
      const confirm = button('确认删除草稿', 'secondary', () => run(async () => {
        await note.save(null)
        close()
        openDrafts('已删除本机草稿。')
      }))
      const options = remove.parentNode
      options.replaceChildren(undo, confirm)
    })
    if (!draft && n) head.append(button('草稿', 'link', () => { close(); openDrafts() }, '草稿 ' + n))
    update()
    form.append(head, origin, issue,
      el('div', 'flex', el('h3', 'fill', '希望助理做什么？'), attach), goal, more, summary,
      current.paused ? el('p', 'warn', '后台推进已暂停，恢复后才会安排。') : '',
      current.broken ? el('p', 'warn', '原授权待核实，当前按 L1 办理。') : '',
      candidates, node, el('div', 'tools finish', save, submitNow),
      draft ? el('div', 'tools', remove) : '',
      controls)
    display(form)
    goal.focus()
  }

  function card(row, source, go) {
    const active = !row.closed && !row.attention && row.phase !== 'draft'
    const progressing = active || row.inFlight
    const tag = row.phase === 'draft' ? '草稿' : row.closed ? row.status :
      ({ acceptance: '待验收', decision: '待决策', review: '待决策', source: '待核对', paused: '已暂停', uncertain: '待核实' })[row.phase] || '待补充'
    const tone = row.closed ? 'muted' : row.phase === 'acceptance' ? 'good' : row.phase === 'draft' || tag === '待补充' ? 'blue' : 'warn'
    const origin = source?.ref || row.sourceRef
    const subject = row.phase === 'decision' && row.next ? row.next : row.title
    const meta = [row.id, subject !== row.title && row.title, origin && '飞书 ' + origin, row.automated && '值守接单',
      progressing && (row.handler || row.responsible), row.due && '截止 ' + row.due, row.closed && when(row.updated)]
    const progress = el('div', 'step-meter')
    if (progressing && row.count > 0) {
      for (let i = 0; i < row.count; i++) progress.append(el('i', i < row.done ? 'done' : ''))
      progress.setAttribute('role', 'progressbar')
      progress.setAttribute('aria-label', '已交回步骤')
      progress.setAttribute('aria-valuemin', '0')
      progress.setAttribute('aria-valuemax', row.count)
      progress.setAttribute('aria-valuenow', row.done)
    }
    const status = row.summary && row.summary !== subject ? row.summary : row.next !== subject && row.next || ''
    const label = button('查看 Work · ' + row.title, 'work-open', go,
      icon(active ? 'clock' : row.closed || row.phase === 'acceptance' ? 'check' : row.phase === 'draft' ? 'pencil' : 'question'),
      el('div', 'fill', el('strong', 'title', subject),
        el('small', 'cut', !active && el('span', 'phase ' + tone, tag), (active ? '' : ' · ') + meta.filter(Boolean).join(' · ')),
        progressing && el('p', 'work-summary', [active ? row.status : '其他步骤仍在进行', row.count > 1 && row.done + '/' + row.count + ' 步',
          status && ![row.handler, row.responsible, row.status].includes(status) && status].filter(Boolean).join(' · ')),
        progressing && row.count > 0 && progress,
        !active && !row.closed && ['review', 'source', 'uncertain', 'paused'].includes(row.phase) && row.next && el('p', 'work-summary', row.next)),
      icon('right'))
    label.title = [row.status, row.summary, row.next, when(row.updated)].filter(Boolean).join(' · ')
    const card = el('div', 'job work-entry flow-card', label)
    card.dataset.row = row.id
    card.dataset.tone = active ? 'blue' : tone
    return card
  }

  const executed = t => t.steps.filter(s => s.kind !== 'decision' && !s.proposal)
  const compiled = s => s.kind === 'tool' && s.target === 'document'
  /** What a step is called: what came of it, or else what it is to do. Several can be in one role's hands. */
  function called(s) {
    if (s.label || s.proposal || s.kind === 'tool') return s.label || (s.proposal ? '出方案' : who(s.target))
    const made = s.phase === 'returned' && s.output?.artifacts || []
    if (!made.length) return s.goal.split(/[：。；;\n]/)[0]
    return made[0].title.replace(/(.)[（(][^（）()]*[）)]$/, '$1').trim() + (made.length > 1 ? ' 等 ' + made.length + ' 份' : '')
  }
  /** Only how it came out. The rest is read in its file, or under `whole`. */
  const lead = text => {
    const lines = text.trim().split('\n').filter(l => l.trim())
    return el('p', 'flow-lead', lines.find(l => !l.startsWith('#')) || lines[0])
  }
  function whole(output, ...asked) {
    const text = output.summary.trim()
    const parts = [...asked, (text.includes('\n') || text.length > 90) && el('p', 'flow-summary', text),
      line('核验', output.verification?.summary), !output.artifacts?.length && line('依据', output.verification?.evidence)].filter(Boolean)
    return parts.length > 0 && section('完整说明', ...parts)
  }

  /** An original opens in Orca, beside the panel. What Orca cannot open is read here instead. */
  function file(item, s, index, run) {
    const a = s.output.artifacts[index], title = compiled(s) ? '汇总文档' : a.title
    const face = (go, sign) => button('打开 · ' + title, 'flow-doc', go, icon('need'), el('span', 'fill', title), sign)
    if (a.ref.startsWith('https://')) {
      const link = external(title, a.ref)
      return face(link.onclick, icon('out'))
    }
    const local = !/^(?:\/|[a-z]+:)/i.test(a.ref) && !a.ref.split('/').some(p => p.startsWith('.'))
    if (!compiled(s) && (!local || a.type === 'commit')) return el('div', 'flow-doc', icon('need'), el('span', 'fill', title), el('small', '', '位置见「记录」'))
    const ask = { workId: item.id, step: s.id, index, request: s.request }
    const preview = el('div'), said = el('p', 'warn')
    const read = async () => {
      const data = await request(compiled(s) ? 'flow-document' : 'flow-preview', ask)
      preview.replaceChildren(data.image ? Object.assign(el('img', 'flow-image'), { alt: title, src: data.image }) : copy('文档内容', data.text))
      open.setAttribute('aria-expanded', 'true')
    }
    const open = face(() => run(async () => {
      if (preview.childElementCount) {
        preview.replaceChildren()
        return open.setAttribute('aria-expanded', 'false')
      }
      if (compiled(s)) return read()
      try {
        const { changed } = await request('flow-file', ask)
        said.textContent = changed ? '这份文件交回后又改过，打开的是现在的内容。' : ''
      } catch (error) {
        if (!/\.(?:md|txt|png|jpe?g|webp)$/i.test(a.ref)) throw error
        await read().catch(() => { throw error })
      }
    }), icon(compiled(s) ? 'down' : 'out'))
    return el('div', '', open, said, preview)
  }
  const files = (item, steps, run) => {
    const known = new Set()
    const rows = steps.flatMap(s => (s.output?.artifacts || []).flatMap((a, index) =>
      known.has(a.ref) ? [] : known.add(a.ref) && [file(item, s, index, run)]))
    return rows.length > 0 && el('div', 'flow-docs', ...rows)
  }

  function output(item, s, run) {
    const result = s.output
    // A compiled copy says nothing its parts do not, so they are what he opens.
    const parts = compiled(s) ? executed(item.ticket).filter(t => t.id !== s.id) : []
    return el('div', 'flow-grid flow-output', !parts.some(t => t.output?.artifacts?.length) && lead(result.summary), files(item, [...parts, s], run),
      !result.verification?.summary && hint('未附验证记录'), !compiled(s) && whole(result))
  }

  /** Where each file lies and which version was handed over. It serves a check, so it stands with the records. */
  function places(item) {
    const rows = executed(item.ticket).flatMap(s => (s.output?.artifacts || []).map(a => {
      const ref = name(el('code', 'flow-ref fill', a.ref), '交付物位置')
      const take = button('复制位置', 'link', async () => {
        try { await navigator.clipboard.writeText(a.ref); take.textContent = '已复制' }
        catch {
          getSelection().selectAllChildren(ref)
          take.textContent = '已选中'
        }
      })
      const proof = s.output.verification
      return el('div', 'flow-block flow-grid', el('strong', '', compiled(s) ? '汇总文档' : a.title), el('div', 'tools', ref, take),
        line('版本', [a.scope, a.version].filter(Boolean).join(' · ')),
        line('依据', proof?.evidence !== a.ref && proof?.evidence), compiled(s) && line('核验', proof?.summary))
    }))
    return rows.length > 0 && section('文件位置与版本', hint('文件放在哪、交回的是哪一版。要核对文件后来有没有被改过时才用得上。'), ...rows)
  }

  function originalLink(s) {
    const rows = state.board.work?.rows || []
    const original = rows.find(r => r.id === s.record) || rows.flatMap(r => r.receipts || []).find(r => r.id === s.record)
    if (s.cycle && original && s.cycle !== (original.cycle || original.rev?.split('.')[0])) {
      return hint('当前编号已有新一轮，请按历史回执核对。')
    }
    return button('查看原执行 · ' + s.record, 'secondary',
      () => openWork(original || { id: s.record, upgrade: s.record.startsWith('upgrade:') && s.record.slice(8) }),
      s.record.startsWith('upgrade:') ? '查看升级或适配报告' : original?.answer ? '答复原任务' : '查看原执行记录')
  }
  function trail(item, run) {
    const ticket = item.ticket
    const timeline = el('div', 'flow-trail')
    const several = new Set(executed(ticket).filter(s => s.kind === 'agent').map(s => s.target)).size > 1
    for (const [index, s] of ticket.steps.entries()) {
      const active = ['running', 'reserved', 'uncertain'].includes(s.phase) || s.record && s.phase === 'ready'
      const back = s.phase === 'returned' && s.output, final = ticket.result && s.id === ticket.final
      const depends = ticket.steps.filter(t => s.requires.includes(t.id))
      const asked = [s.feedback && line('补充', s.feedback), (s.path || s.at) && line('条件', s.path || when(s.at)),
        s.doneWhen && s.doneWhen !== ticket.doneWhen && line('要求', s.doneWhen), ...(s.inputs || []).map(text => line('材料', text))]
      const details = back && !final
        ? el('div', 'flow-grid', lead(back.summary), files(item, [s], run),
          !back.verification?.summary && hint('未附验证记录'),
          !ticket.result && (back.gaps || []).map(gap => el('p', 'warn', '待补 · ' + gap)), whole(back, line('目标', s.goal), ...asked))
        : el('div', 'flow-grid', el('p', '', s.goal), ...asked)
      if (s.record) {
        details.append(line('原编号', s.record))
        if (s.observed?.next) details.append(line('下一步', s.observed.next))
        if (!final) details.append(originalLink(s))
      }
      if (!back && s.progress && s.progress !== s.observed?.next) details.append(line('进展', s.progress))
      if (s.wait) details.append(line('等待', s.wait.message))
      if (s.phase === 'waiting' && depends.length) details.append(line('要等', depends.map(called).join('、')))
      if (!active && s.chat && s.model !== undefined && ticket.home === state.project.path) {
        const go = button('查看会话 · ' + (index+1), 'link', () => run(async () => {
          await request('flow-open', { workId: item.id, request: s.request })
        }), '回到会话', icon('out'))
        details.append(el('div', 'flex', el('small', 'fill', s.model || ''), go))
      }
      const label = el('summary', '', el('span', 'flow-index', s.phase === 'returned' ? '✓' : index + 1),
        el('span', 'fill', el('strong', '', called(s)), el('small', '', [several && s.kind === 'agent' && who(s.target),
          s.attempt > 1 && '第 ' + s.attempt + ' 轮'].filter(Boolean).join(' · '))),
        el('span', 'flow-phase', s.phase === 'returned' ? when(s.returned) : s.observed?.status || (s.record && s.phase === 'ready' ? '等回执' : phase[s.phase])), icon('down'))
      const node = el('details', 'flow-step ' + s.phase, label, details)
      if (active || item.phase === 'review' && !s.proposal || item.phase === 'draft') node.open = true
      timeline.append(node)
    }
    return timeline
  }

  function decide(item, q, act) {
    const label = '答复 · ' + q.goal
    const key = item.id + '/' + q.request
    const text = input(label, drafts.get(key) || '', q.options.length ? '选择上面的方案，或写下其他安排…' : '写下你的决定…', 800)
    const submit = button('提交决定', 'primary', () => act('answer', { step: q.id, request: q.request, answer: text.value.trim() }, key), '提交')
    const options = q.options.map(opt => button(opt, 'secondary choice', () => {
      text.value = opt
      text.oninput()
    }, el('span', 'fill', opt), opt === q.suggestion && el('small', 'good', '助理建议')))
    const sync = () => {
      for (const [i, option] of options.entries()) option.setAttribute('aria-pressed', String(q.options[i] === text.value.trim()))
      submit.disabled = !text.value.trim()
    }
    text.dataset.saved = '' // Reading the Work again brings it back.
    text.oninput = () => { drafts.set(key, text.value); sync() }
    sync()
    const before = item.ticket.steps.findIndex(s => q.before.includes(s.id))
    return el('section', 'flow-grid decision', el('strong', '', q.goal),
      before >= 0 && hint('第 ' + (before+1) + ' 步前需要答复' + (item.inFlight ? '，其他步骤还在办理' : '')),
      q.suggestion && !q.options.includes(q.suggestion) && line('建议', q.suggestion),
      options.length > 0 && el('div', 'choice-list', options), text, submit)
  }
  const messages = { edit: '已保存委托约定', answer: '答复已记入原问题，条件齐全后自动接续。', approve: '已确认方案', start: '已交办',
    adopt: '草稿已接入工作台，核对后再交办。',
    'refresh-source': '已核对最新原单，后续沿用原授权。', 'archive-source': '已按原版本留档，没有签收新范围。',
    'accept-result': '本机交件已验收，飞书状态没有改变。', rework: '已退回指定步骤，保留前面有效的交件。',
    pause: '已暂停新安排，已发出的会话仍可能交件。', resume: '已恢复推进', cancel: '已撤回', material: '已补充，后续交接时生效。',
    lower: '已调低档位', reconnect: '已重新核对工作区', reconcile: '已登记核实结果', revise: '已更新方案，请核对后再执行。' }
  /** What was left open, each with its own answer. They go back in one round, to a step he can change. */
  function gapList(item, act) {
    const t = item.ticket, { gaps } = t.result
    const tasks = executed(t), hands = tasks.some(s => s.kind !== 'tool') ? tasks.filter(s => s.kind !== 'tool') : tasks
    const after = first => tasks.reduce((ids, s) => s.requires.some(id => ids.has(id)) ? ids.add(s.id) : ids, new Set([first.id]))
    // The engine names the step in a gap of its own.
    const source = gap => tasks.find(s => s.output?.gaps?.includes(gap)) || gap && tasks.find(s => gap.startsWith(s.id + ' · ')) || hands.at(-1)
    /** One who only checks cannot put it right, so it goes back to whoever made what was checked. */
    function maker(s) {
      if (!hands.includes(s) || s.target !== 'tester' && !s.testOnly && !s.checkOnly) return s
      return hands.findLast(h => h.id !== s.id && !h.record && h.target !== 'tester' && !h.testOnly && !h.checkOnly && after(h).has(s.id)) || s
    }
    const kept = notes.onGaps(item.id), letGo = gap => kept.off.has(gap)
    const answers = new Map()
    const note = hint(''), head = el('strong', 'warn')
    const quote = (gap, most) => '「' + (gap.length > most ? gap.slice(0, most) + '…' : gap).replace(/\s+/g, ' ') + '」'
    const chosen = item.id + '/from'
    const said = () => [...answers].filter(([gap, text]) => text.value.trim() && !letGo(gap))
    /** Unless he says otherwise: the last step that takes in all he answered, so nothing before it is done again. */
    function target() {
      const picked = tasks.find(s => s.id === drafts.get(chosen))
      if (picked) return picked
      const from = said().map(([gap]) => maker(source(gap)))
      return hands.findLast(s => from.every(f => after(s).has(f.id))) || from[0]
    }
    /** An answer to a step that is not done again would reach no one who can use it. It waits for the next round. */
    const sent = () => {
      const to = target(), again = to.record ? new Set([to.id]) : after(to) // A record is checked, and what follows it stays.
      return said().filter(([gap]) => !gap || again.has(source(gap).id))
    }
    function message() {
      const refs = target().record ? [] : tasks.filter(s => !compiled(s) && after(target()).has(s.id)).flatMap(s => s.output?.artifacts || []).map(a => a.ref)
      const all = most => [...sent().map(([gap, text]) => (gap ? quote(gap, Math.max(most, 40)) : '') + text.value.trim()),
        kept.off.size > 0 && '先不管，别再列为缺口 · ' + [...kept.off].map(gap => quote(gap, most)).join('')].filter(Boolean).join('\n')
      // Whole where it fits: two gaps can begin alike.
      const fits = [400, 40, 24, 12].flatMap(most => [refs.length > 0 && all(most) + '\n在原稿上改 · ' + refs.join('、'), all(most)])
      return fits.find(text => text && text.length <= 500) || all(12)
    }
    const send = button('交给助理改', 'primary', () => {
      const going = sent()
      return act('rework', { step: target().id, note: message() }, () => {
        for (const [gap] of going) kept.words.delete(gap)
        kept.keep()
        drafts.delete(chosen)
      })
    })
    const accept = button('不补了，验收', 'secondary', () => act('accept-result', { acceptGaps: true, seenGaps: gaps }))
    const back = select('从哪一步改起', tasks.map((s, i) => [s.id, i + 1 + ' · ' + called(s)]), t.final, id => { drafts.set(chosen, id); sync() })
    back.dataset.saved = ''
    const where = el('label', 'flex flow-from', el('span', 'muted', '从哪一步改起'), back)
    function sync() {
      const some = said().length > 0
      if (!some) drafts.delete(chosen)
      const going = some ? sent() : [], long = going.length > 0 && message().length > 500
      const rest = gaps.filter(gap => !letGo(gap)).length
      send.disabled = !going.length || long
      accept.disabled = some
      where.hidden = !some || tasks.length < 2
      if (some) back.value = target().id
      head.textContent = [rest && '还有 ' + rest + ' 处没定或没补', rest < gaps.length && gaps.length - rest + ' 处先不管'].filter(Boolean).join(' · ')
      head.className = rest ? 'warn' : 'muted'
      // With nothing left to settle, signing is what comes next.
      accept.className = rest ? 'secondary' : 'primary'
      send.className = rest || some ? 'primary' : 'secondary'
      const again = some && after(target()).size - 1
      const held = said().filter(([gap]) => !going.some(([other]) => other === gap)).map(([gap]) => quote(gap, 16)).join('')
      note.textContent = long ? '合起来不能超过 500 字，请写短一点。' : some
        ? !going.length ? held + '不归这一步管，请改选从哪一步改起。' :
          [target().record ? '保留原交件，请' + who(t.responsible) + '只读补核。' : again > 0 && '后面 ' + again + ' 步跟着重做。',
            held && held + '不归这一步管，这次不发。答复先留着，改完再发。'].filter(Boolean).join('')
        : (rest ? '写了答复就交给助理改。' : '') + (t.source ? '验收只收这份交件，飞书原单不变。' : '')
    }
    const row = (gap, label, holder) => {
      const text = input(gap ? '答复 · ' + gap : label, kept.words.get(gap) || '', holder, 300)
      text.dataset.saved = '' // Reading the Work again brings it back.
      text.oninput = () => {
        text.value ? kept.words.set(gap, text.value) : kept.words.delete(gap)
        kept.keep()
        sync()
      }
      answers.set(gap, text)
      const reply = button(gap ? '答复这条 · ' + gap : label, 'link', () => {
        text.hidden = !text.hidden
        reply.setAttribute('aria-expanded', String(!text.hidden))
        if (!text.hidden) text.focus()
      }, gap ? '答复' : label)
      const line = el('div', 'flow-gap', gap && el('p', 'fill', gap), reply)
      const drop = gap && button('先不管 · ' + gap, 'link', () => {
        kept.off[letGo(gap) ? 'delete' : 'add'](gap)
        kept.keep()
        show()
        sync()
      }, '先不管')
      /** Let go, it keeps what he wrote, in case he takes it up again. */
      const show = () => {
        const gone = letGo(gap)
        line.classList.toggle('gone', gone)
        reply.hidden = gone
        text.hidden = gone || !text.value
        reply.setAttribute('aria-expanded', String(!text.hidden))
        if (!gap) return
        drop.textContent = gone ? '改回来' : '先不管'
        drop.setAttribute('aria-label', drop.textContent + ' · ' + gap)
      }
      show()
      line.append(...[drop, text].filter(Boolean))
      return line
    }
    const list = el('section', 'flow-grid flow-gaps', head,
      ...gaps.map(gap => row(gap, '', '写下你的决定，或怎么补…')), row('', '还有别的要改', '写明哪一处、怎么改…'))
    sync()
    list.append(where, note, el('div', 'tools finish', accept, send))
    return list
  }
  function reviewResult(item, act) {
    if (item.ticket.result.gaps?.length) return gapList(item, act)
    const choices = executed(item.ticket).map(s => [s.id, called(s)])
    const help = hint('')
    const submit = button('确认退回', 'secondary', () => act('rework', { step: back.value, note: note.value.trim() }))
    const update = value => {
      const original = item.ticket.steps.find(s => s.id === value)?.record
      help.textContent = original ? '保留原交件，请' + who(item.ticket.responsible) + '只读补核。需要重新执行时，回原记录另行确认。' :
        '仅重新安排选中步骤和使用它交件的后续步骤。'
      submit.textContent = original ? '交给' + who(item.ticket.responsible) + '补核' : '确认退回'
      submit.setAttribute('aria-label', submit.textContent)
    }
    const back = select('退回到哪一步', choices, item.ticket.final, update)
    update(back.value)
    const note = input('退回意见', '', '写明哪一处需要补充或调整')
    return el('div', 'flow-grid', el('div', 'tools', el('span', 'hint fill', '仅验收本机交件'),
      button('验收通过', 'primary', () => act('accept-result'))), section('退回修改', back, note, help, submit))
  }
  function handBack(s, act, planning) {
    const note = input('核实依据', '', '原会话、提交记录、写入回执或检查结论')
    const stopped = box('我已确认原执行者停止，并核清了在途结果', false)
    const choose = select('核实后如何处理', [['reclaim', '只接回，保持暂停'], ...(!planning ? [['delivered', '已有交件，补登记结果']] : [])],
      'reclaim', value => { summary.hidden = value !== 'delivered' })
    const summary = input('实际交件', '', '已核实的结果、交付物及位置', 1600)
    summary.hidden = true
    const body = section('核实并接回', hint('不会停止进程。先查看原执行者和写入结果，避免重复操作。'),
      note, choose, summary, stopped, button('确认核实结果', 'secondary', () => act('reconcile', {
        request: s.request, stopped: stopped.firstChild.checked, note: note.value.trim(),
        delivered: choose.value === 'delivered', summary: summary.value.trim(), verification: note.value.trim()
      })))
    body.open = s.phase === 'uncertain'
    return body
  }
  function editDraft(ticket, act, roles, cancel) {
    const goal = input('委托目标', ticket.goal, '', 1600, 3)
    const owner = select('负责交回', roles.filter(r => ticket.roles.includes(r.card)).map(r => [r.card, r.label]), ticket.responsible)
    const done = input('交付要求', ticket.doneWhen, '', 600)
    const limits = input('范围和保留决定', ticket.boundaries, '', 600)
    const due = name(Object.assign(el('input'), { type: 'date', value: ticket.due || '' }), '截止日期')
    const artifact = box('最终交件必须附文件、截图或链接', !!ticket.requireArtifact)
    const save = button('保存约定', 'primary', () => act('edit', { spec: {
      goal: goal.value, responsible: owner.value, doneWhen: done.value, boundaries: limits.value,
      requireArtifact: artifact.firstChild.checked, due: due.value, acceptance: policy().acceptance !== false } }))
    return el('div', 'flow-box flow-grid', field('委托目标', goal), field('负责交回', owner),
      field('交付要求', done), artifact, field('范围和保留决定', limits), field('截止日期', due),
      el('div', 'tools finish', button('取消编辑', 'secondary', cancel), save))
  }
  function controls(item, act, run) {
    const t = item.ticket
    const active = t.steps.find(s => ['running', 'uncertain', 'reserved'].includes(s.phase))
    const group = el('div', 'flow-grid')
    if (item.records?.length && !t.result) group.append(hint('暂停或撤回只影响这份 Work。要停止原执行，请回原记录操作。'))
    if (active) group.append(handBack(active, act, t.planning))
    if (!t.result) {
      const ref = input('补充材料', '', '讨论结论、路径或 PRD 链接')
      group.append(section('补充材料', ref, button('加入本单', 'secondary', () => act('material', { note: ref.value.trim() }))))
    }
    const other = el('div', 'flow-grid')
    if (t.level > 1 && !t.result && !t.draft) {
      const lower = select('调低自主程度', levels.slice(0, t.level-1), '1')
      other.append(hint('调低后，开始后续步骤前重新确认。已发出的会话仍会交回。'),
        el('div', 'tools', lower, button('调低档位', 'secondary', () => act('lower', { level: Number(lower.value) }))))
    }
    if (!active) {
      const note = input('撤回原因', '', '为什么撤回这次委托？', 500, 1)
      other.append(note, button('确认撤回', 'secondary', () => act('cancel', { note: note.value.trim() })))
    }
    if (other.childElementCount) group.append(section('委托管理', other))
    return group
  }

  const originalOf = item => state.board.rows.find(r => item.workRow && r.workRow === item.workRow ||
    item.sourceId && r.workId === item.sourceId)
  // Reading the board must not change the Work. Project the same next action on all cards and in the dialog.
  function present(item) {
    if (!item.flow || item.closed || item.phase === 'source' || item.phase === 'uncertain') return item
    const version = item.ticket?.source?.version || item.sourceVersion
    const current = version && originalOf(item)?.fingerprint
    if (!current || current === version) return item
    return { ...item, phase: 'source', status: '核对原单', attention: true,
      next: item.inFlight ? '原单已有变化，等在途结果交回后再核对。' : '原单已有变化，请先核对最新进展。' }
  }

  /** In a window of its own, or in the card on the desk when there is a `host`. */
  async function open(row, related = [], questions = [], host) {
    const project = state.project.key
    if (!host) busy(true)
    let view
    try { view = await request('flow-detail', { workId: row.id }) } finally { if (!host) busy(false) }
    const { item, runner, document: text } = view
    const t = item.ticket
    const visible = present(item)
    const check = visible.phase === 'source'
    const ok = runner.editable && !runner.issue && !item.closed && !check && item.phase !== 'uncertain'
    const { node, run } = reporter(), granted = policy().revision // As this page shows it. A card may stay open while it changes.
    const reload = async () => {
      if (t.source && !item.closed && state.page === 'desk') await refresh()
      if (project === state.project?.key) await (host ? host.reload() : openWork(item))
    }
    if (host) host.renew = () => run(reload)
    const act = (action, data = {}, draft) => run(async () => {
      const reply = await request('flow-action', { action, workId: item.id, revision: item.revision, confirm: true, ...data })
      if (draft && reply.item.phase !== 'source') typeof draft === 'function' ? draft() : drafts.delete(draft)
      if (reply.item.closed) notes.onGaps(item.id).clear()
      if (!host) close()
      if (reply.item.phase === 'source') return reload()
      const finish = reply.item.closed || ['answer', 'approve', 'start', 'rework'].includes(action)
      const message = t.personal && action === 'accept-result' ? '交件已验收。本机原件可单独办结。' : messages[action]
      const stay = !reply.item.closed && (!finish || reply.item.questions > 0 || ['review', 'draft'].includes(reply.item.phase))
      host?.settle(stay)
      // From its card he goes on where he is. Only a draft leaves for the list of what is under way.
      await changed(finish && (!host || state.tab === 'drafts') ? reply.item : null, message)
      if (stay && !host) await openWork(reply.item)
    })
    // A separate discussion opened after handoff must not hide the original session.
    const here = t.home === state.project.path // Orca opens an execution only from the workspace that started it.
    // Tool steps (e.g. compiling a report) have no chat. History also covers superseded attempts.
    const execution = here && (t.events.findLast(e => e.action === 'launch') ||
      t.steps.findLast(s => s.chat && s.model !== undefined))
    // Work started from an original keeps its session with that commission, not in its own steps.
    const commission = t.steps.findLast(s => s.record?.startsWith('job:'))?.record
    // Looked up at the click as well: a card stays open, and by then he may have started one.
    const talks = () => {
      const chats = conversations().filter(c => canResume(c) && c.currentWork === item.id)
      const first = chats.find(c => c.at <= Date.parse(t.created)) || !execution && !commission && chats[0]
      // One that is closed may be past reopening, so it never stands in the way of a new one.
      // Nor does one Orca cannot tell about, such as a chat in a terminal: both are offered then.
      return { first, separate: chats.find(c => c !== first && c.live !== 'closed') }
    }
    const revisit = async e => {
      const reply = await request('flow-open', { workId: item.id, request: e.request })
      if (!reply.moved) return
      close()
      await changed(null, reply.message)
    }
    const discussWork = chat => discuss('关于 ' + item.id + '，先和我讨论一下当前进展。', null, { chat, currentWork: item.id })
    const { first, separate } = talks()
    const label = first || execution || commission ? '继续讨论' : '新开讨论'
    const talk = () => {
      const { first } = talks()
      return first || !execution && !commission ? discussWork(first || undefined)
        : execution ? revisit(execution) : discussWork({ id: commission })
    }
    const body = el('div', 'form flow full-page flow-detail',
      !host && el('div', 'page-head', button('返回列表', 'link', close, icon('back'), '返回'),
        el('h2', '', item.id), button('刷新详情', 'link', () => run(reload), icon('refresh'), '刷新')),
      el('div', 'flow-grid flow-head', t.goal !== host?.title && el('h3', '', t.goal),
        !host && el('div', 'flex', el('strong', 'state ' + (visible.attention ? 'warn' : item.closed ? 'good' : 'blue'), visible.status),
          el('small', 'fill', assistant.grade(t.draft ? policy() : t)), t.due && el('small', '', '截止 ' + t.due)),
        // He is about to let it go on. The grade it goes on under stands where he does that.
        host && !item.closed && (t.draft || t.review) && el('small', '', assistant.grade(t.draft ? policy() : t) + ' · ' + who(t.responsible) + '负责跟进和交回')))
    const panes = el('nav', 'work-panes')
    panes.setAttribute('aria-label', 'Work 详情')
    const progress = el('div', 'flow-grid work-pane')
    const contract = el('div', 'flow-grid work-pane')
    const log = el('div', 'flow-grid work-pane')
    for (const [label, pane] of [['进度', progress], ['约定与资料', contract], ['记录', log]]) {
      const tab = button(label, '', () => {
        for (const child of panes.children) child.setAttribute('aria-pressed', String(tab === child))
        for (const panel of [progress, contract, log]) panel.hidden = panel !== pane
        if (!host) dialog.scrollTop = 0
      })
      tab.setAttribute('aria-pressed', String(pane === progress))
      tab.dataset.free = '' // It only turns a page, and is turned back to by itself while the card is read again.
      pane.hidden = pane !== progress
      panes.append(tab)
    }
    body.append(el('div', 'flex pane-bar', panes, button(label, 'link', () => run(talk), icon('question'), label, icon('out'))), progress, contract, log, node)
    // What a finished shift left behind cannot be answered here. It is kept with the records.
    for (const part of questions) (part.querySelector('.duty-note') ? log : progress).append(part)
    if (runner.adopt) progress.append(el('div', 'flow-box flow-grid', hint('这份草稿来自命令行。接入后可补充材料和步骤，确认交办前不会启动。'),
      button('接入工作台', 'secondary', () => act('adopt'))))
    if (runner.issue) progress.append(el('div', 'flow-box flow-grid', el('p', 'warn', runner.issue),
      runner.reconnect && button('核对并恢复授权', 'secondary', () => act('reconnect'))))
    if (runner.caution) progress.append(el('p', 'warn', runner.caution))
    if (t.personal) {
      const original = notebook.rows().find(r => r.key === t.personal.key)
      progress.append(line('本机事项', t.personal.ref + ' · ' + t.personal.title))
      if (original) progress.append(button('查看本机记录', 'link', () => notebook.open(original, () => host ? close() : openWork(item))))
    }
    if (t.source) {
      const original = originalOf(item)
      const mode = t.source.mode || 'follow'
      if (check || !original?.url) progress.append(line(check ? '交办时' : '原单', [t.source.ref, t.source.title, check ? '' : original?.state || '按交办时版本'].filter(Boolean).join(' · ')))
      if (original?.url) progress.append(check ? external('查看飞书原单', original.url) : el('div', 'flex flow-origin',
        button('查看飞书原单', 'link', external('', original.url).onclick, el('span', '', t.source.ref + ' · ' + t.source.title), icon('out')),
        el('small', '', original.state)))
      if (check) {
        const sameTitle = original?.title && original.title === t.source.title
        const box = el('div', 'flow-block flow-grid', el('p', 'warn', t.sourceIssue || visible.next),
          original && line('当前', [!sameTitle && original.title, original.state].filter(Boolean).join(' · ')),
          sameTitle && original.fingerprint !== t.source.version && hint('标题没变。请打开飞书原单，核对内容、归属和进展。'))
        if (runner.editable && !runner.issue && !item.inFlight) {
          const done = t.steps.filter(s => s.phase === 'returned' && !s.proposal)
          if (original?.fingerprint && original.intents?.includes('handle')) {
            const step = done.length && select('从哪一步重新核对', done.map(s => [s.id, s.goal.slice(0, 62)]), done[0].id)
            const scope = mode === original.handling ? mode : 'follow'
            if (step) box.append(field('若范围已变，从此步重新核对', step), hint('将重做所选步骤和依赖它的后续步骤，历史交件保留。'))
            if (scope !== mode) box.append(hint('归属或阶段变化，本次只能改为只读跟进。'))
            box.append(button('已核对，按最新原单继续', 'secondary', () => act('refresh-source',
              { row: original.key, version: original.fingerprint, mode: scope, step: step?.value })))
          } else box.append(hint('先刷新工作台，核对账号及原单是否仍在当前项目。'))
          if ((t.sourceIssue || t.result) && t.steps.every(s => s.phase === 'returned') && !t.planning && !item.questions) {
            box.append(button('仅留档原版本交件', 'link', () => act('archive-source')))
          }
        }
        progress.append(box)
      }
    }
    if (runner.paused && !item.closed) progress.append(el('div', 'tools', el('span', 'warn fill', '后台推进已暂停'), settings('link')))
    if (t.paused && !item.closed) progress.append(el('div', 'flow-block', el('p', 'warn', t.paused),
      ok && button('恢复推进', 'primary', () => act('resume'))))
    if (t.cancelReason) progress.append(line('撤回', t.cancelReason))
    const final = t.steps.find(s => s.id === t.final)
    if (t.result && final) {
      const heading = item.phase === 'cancelled' ? '撤回前的交件' : t.signed ? '已验收' : '交付结果'
      const open = item.phase === 'acceptance' && ok, { gaps = [] } = t.result
      progress.append(el('div', 'flow-grid', el('strong', item.phase === 'cancelled' ? 'muted' : 'good', heading),
        output(item, { ...final, output: t.result }, run), final.record && originalLink(final),
        !open && gaps.length > 0 && section('没定或没补 · ' + gaps.length, ...gaps.map(gap => el('p', '', gap)))))
      if (open) progress.append(reviewResult(item, act))
    }
    const uncertain = item.phase === 'uncertain'
    if (uncertain || ['waiting', 'external'].includes(item.phase)) {
      progress.append(el('p', 'warn', uncertain && runner.session === 'closed'
        ? '执行会话已关闭。' + item.next : item.next))
    }
    const confirmDraft = t.draft ? button('确认交办', 'primary', () => act('start', { authorization: granted })) :
      button('确认方案并执行', 'primary', () => act('approve'))
    if (t.draft && ok) {
      const editor = el('div')
      const edit = button('完善草稿', 'link', () => run(async () => {
        const { roles } = await request('flow-options')
        editor.replaceChildren(editDraft(t, act, roles, () => { editor.replaceChildren(edit); confirmDraft.hidden = false }))
        confirmDraft.hidden = true
        editor.querySelector('textarea').focus()
      }))
      editor.append(edit)
      progress.append(editor)
    }
    const pending = t.decisions.filter(q => q.phase === 'waiting')
    for (const q of pending) progress.append(ok ? decide(item, q, act) : line('待决', q.goal))
    const summary = t.steps.find(s => s.proposal)?.output?.summary
    if (item.phase === 'review' && summary) progress.append(line('方案', summary))
    if (!(item.phase === 'dispatch' && runner.session === 'working') && !item.closed && !item.attention && item.summary && !t.steps.some(s => s.phase === 'ready' && s.progress === item.summary)) {
      progress.append(line('当前', item.summary))
    }
    if (item.phase === 'review' && t.boundaries) progress.append(line('边界', t.boundaries))
    const count = el('small', '', t.result ? item.count + ' 步，已交回' : '已交回 ' + item.done + ' / ' + item.count + ' 步')
    const timeline = trail(item, run), steps = el('div', 'flow-grid', timeline)
    // Once it is handed over, how it went is history. It folds under one line.
    progress.append(t.result ? el('details', 'band flow-past', el('summary', '', el('strong', 'fill', '工作进度'), count, icon('down')), steps)
      : el('div', 'flow-grid band', el('div', 'flex', el('strong', 'fill', '工作进度'), count), steps))
    for (const r of related.filter(r => !r.flow && !item.records?.includes(r.id))) {
      progress.append(button('关联执行 · ' + r.id, 'link', () => openWork(r), r.kind + ' · ' + r.title + ' · ' + r.status))
    }
    if (ok && (t.draft || t.review && !t.paused)) {
      const plan = el('div')
      const edit = button('调整分工', 'secondary', () => run(async () => {
        const { roles } = await request('flow-options')
        const editorUI = editor(roles, t.steps.filter(s => !s.proposal), pending)
        plan.replaceChildren(el('div', 'flow-grid flow-box', editorUI.body, button('更新方案', 'primary',
          () => act('revise', editorUI.value()))))
        plan.scrollIntoView({ block: 'nearest' })
        edit.hidden = confirmDraft.hidden = true
      }))
      const editable = !t.steps.some(s => s.record || s.phase === 'returned' && !s.proposal)
      progress.append(el('div', 'tools finish', editable && edit, confirmDraft), plan)
    }
    const answered = t.decisions.filter(q => q.phase === 'returned')
    if (answered.length) progress.append(section('已答问题 · ' + answered.length, ...answered.map(q =>
      el('div', 'flow-block', el('strong', '', q.goal), line(who(q.output.by), q.output.answer)))))
    const facts = el('div', 'flow-grid', line('编号', t.id), line('负责', who(t.responsible)), line('档位', assistant.grade(t.draft ? policy() : t)),
      line('截止', t.due), t.template && line('办理模板', t.template.name + ' · 第 ' + t.template.version + ' 版' + (t.template.custom ? ' · 本次已调整' : '')),
      t.automatic && line('接手依据', '值守授权 · ' + (t.source?.ref || '') + ' · ' + t.automatic.shift),
      line('交付', t.doneWhen || '按委托目标交回'), line('边界', t.boundaries || '按项目与岗位原有权限'),
      t.requireArtifact && line('交付物', '必须附文件、截图或链接'),
      t.personal && section('交办时的本机记录', line('原件', t.personal.kind + ' · ' + t.personal.ref),
        line('内容', t.personal.body), line('说明', t.personal.context), line('状态', t.personal.state), line('截止', t.personal.due)),
      t.source && line('原件', t.source.table + ' · ' + t.source.ref + (t.source.mode === 'work' ? ' · 本机办理' : ' · 只读核对')),
      ...t.materials.map(ref => line('材料', ref)), line('接手', (t.draft ? policy().acceptance !== false : t.acceptance) ? '等本人验收' : '交回即结束'),
      hint(t.home))
    contract.append(facts)
    const history = el('div', 'flow-history')
    const appendHistory = ({ events, earlier }) => {
      for (const e of events.slice().reverse()) {
        const previous = e.action === 'launch' && t.home === state.project.path && !t.steps.some(s => s.request === e.request)
        // The engine's own handing over says nothing he can use. It is kept in the record, not listed.
        if (['reserve', 'launch', 'accept', 'protect'].includes(e.action) && !previous) continue
        const text = e.message.trim(), refs = e.output?.artifacts || []
        const row = [el('small', '', when(e.at)), el('span', 'fill', el('span', 'muted', who(e.actor) + (e.attempt > 1 ? ' 第 ' + e.attempt + ' 轮' : '') + '　'), el('span', '', text.split('\n')[0]))]
        history.append(refs.length || text.includes('\n') || text.length > 40
          ? el('details', 'flow-event', el('summary', '', ...row, icon('down')), el('p', '', text), refs.map(a => el('code', 'flow-ref', a.ref)))
          : el('div', 'flow-event', ...row, previous && button('查看当时的会话', 'link', () => run(() => revisit(e)))))
      }
      if (earlier) {
        const more = button('查看更早的交接记录', 'link', () => run(async () => {
          const page = await request('flow-history', { workId: item.id, before: earlier })
          more.remove()
          appendHistory(page)
        }))
        history.append(more)
      }
    }
    appendHistory(t)
    log.append(...[places(item)].filter(Boolean), section('交接单', copy('交接单', text)), history)
    const active = t.steps.find(s => ['running', 'uncertain', 'reserved'].includes(s.phase))
    const tools = el('div', 'tools progress-tools')
    if (label === '继续讨论') {
      if (separate) tools.append(button('回到独立讨论', 'link', () => run(() => discussWork(talks().separate || separate))))
      if (!separate?.live) tools.append(button('新开独立讨论', 'link', () => run(() => {
        const { separate } = talks()
        return discussWork(separate?.live ? separate : undefined)
      })))
    }
    const controlsPanel = el('div', 'flow-grid intervention')
    const intervention = button('中途介入', 'secondary', () => {
      controlsPanel.hidden = !controlsPanel.hidden
      intervention.setAttribute('aria-expanded', String(!controlsPanel.hidden))
      if (!controlsPanel.hidden) controlsPanel.scrollIntoView({ block: 'nearest' })
    })
    if (active?.chat && active.model !== undefined && t.home === state.project.path) {
      const status = { working: active.phase === 'reserved' ? '执行会话已启动，正在等接手回执' : '执行会话正在处理', waiting: '执行会话在等待，请进入会话核对',
        blocked: '执行会话遇到阻碍，请进入会话核对', closed: '执行会话已关闭，交件尚未核实。请查看原会话，核实前不会重派。' }
      if (!uncertain || runner.session !== 'closed') timeline.before(
        el('p', ['closed', 'blocked', 'waiting'].includes(runner.session) ? 'warn' : 'hint',
          status[runner.session] || (runner.session ? '会话已停下，仍需核实交件' : '暂时无法读取会话状态，可进入原会话核对')))
      tools.append(button('查看执行会话', 'secondary', () => run(() => revisit(active)),
        icon('out'), '查看执行会话'))
    }
    if (runner.editable) {
      const live = !t.draft && !t.result && !uncertain
      controlsPanel.hidden = live && item.phase !== 'uncertain' && !t.paused
      intervention.setAttribute('aria-expanded', String(!controlsPanel.hidden))
      if (live) tools.append(intervention)
      if (live && !t.paused) controlsPanel.append(hint('暂停只影响后续步骤。已发出的会话需在原会话中停止，核实结果后才能接回。'),
        button('暂停后续安排', 'secondary', () => act('pause')))
      controlsPanel.append(controls(item, act, run))
    }
    // Handed over, there is nothing left to step into. What can still be done to the Work stands with its terms.
    if (t.result) contract.append(tools, controlsPanel)
    else timeline.before(tools, controlsPanel)
    if (!item.closed && !t.result && runner.checked) {
      const budget = t.steps.some(s => s.kind === 'agent' && s.phase !== 'returned') ? ' · 本轮还可开启 ' + t.remaining + ' 次会话' : ''
      const next = runner.nextCheck > Date.now() ? ' · 预计下次核对 ' + checkTime(runner.nextCheck) : ''
      progress.append(hint('上次核对 ' + checkTime(runner.checked) + next + budget))
    }
    if (host) return body
    display(body)
  }
  return { open, card, create, fromNote, saved, draftCard, settings, finding, patrol, present, configure, templates }
}
