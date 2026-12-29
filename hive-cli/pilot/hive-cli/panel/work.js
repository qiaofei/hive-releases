// Each click re-reads its original. Work text is always plain, including links and commands.
window.hiveWork = ({ state, el, button, icon, group, hit, tooLong, request, show, dialog, busy, tell, render, taskTools, waiting, held, shelf, store, goals, upgradeReport }) => {
  const clock = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
  const when = value => value ? clock.format(new Date(value)) : ''
  const close = () => dialog.close()
  const dev = row => row.id.startsWith('dev:') ? row.id.slice(4) : ''
  const assignment = row => [row.responsible && '负责交回 ' + row.responsible,
    row.handler && '当前经办 ' + row.handler].filter(Boolean).join(' · ')
  const answers = new Map()
  let known = [] // One entry for each card, renewed by place() before anything is drawn.
  let read = 0
  const checked = label => {
    const field = el('input')
    field.type = 'checkbox'
    field.name = 'checked'
    field.value = 'yes'
    return el('label', 'work-check', field, label)
  }

  const same = (original, row) => row.id === original.workId || !!original.workRow && original.workRow === row.workRow
  const named = (original, row) => !!dev(row) && !!original.tasks?.includes(dev(row))

  function linked(original) {
    return state.board.work?.rows?.find(r => (!r.closed || r.reserved) && same(original, r) || !r.closed && named(original, r))
  }

  /** The record behind a row, also when it is finished and no longer on the board. */
  function original(row) {
    const { originals, rows = [], recent = [] } = state.board
    return originals?.[row.id] || rows.find(r => same(r, row) || named(r, row)) || recent.find(chat => chat.job === row.id)
  }

  /** What a row says and where it goes. How its chat is doing right now beats the last note about it. */
  function say(row) {
    const source = original(row), { live, phase } = row
    if (row.stageLabel) {
      if (row.attention) return { place: 'look', tone: 'warn', text: row.status }
      return row.closed ? { place: 'closed', tone: 'good', text: row.status }
        : { place: 'active', tone: 'blue', text: row.status }
    }
    const running = live === 'working' || !!dev(row) && row.status !== '中途断了' &&
      !['stopped', 'stuck', 'need_human', 'planned'].includes(phase)
    if (!row.closed && source?.done) {
      const text = '原单' + (source.state.startsWith('已') ? source.state : '「' + source.state + '」')
      return running ? { place: 'active', tone: 'warn', text: text + '，AI 还在跑', over: true } : { place: 'closed', tone: 'muted', text, over: true, ended: true }
    }
    if (row.closed) return row.attention ? { place: 'look', tone: 'warn', text: row.status } : { place: 'closed', tone: 'good', text: row.status }
    if (['waiting', 'blocked'].includes(live)) return { place: 'ask', tone: 'warn', text: '等你回话', over: phase !== 'decision' }
    if (phase === 'uncertain') return { place: 'look', tone: 'warn', text: row.status }
    if (live === 'working') return { place: 'active', tone: 'blue', text: '正在办', over: true }
    if (phase === 'decision' || row.answer) return { place: 'ask', tone: 'warn', text: '等你回话' }
    if (['dispatch', 'doing'].includes(phase) && ['done', 'closed'].includes(live)) {
      return { place: 'look', tone: 'warn', text: live === 'done' ? '这轮说完了，去看看' : '会话关了，没交回', over: true, idle: true }
    }
    return { place: row.attention ? 'look' : 'active', tone: row.attention ? 'warn' : 'blue', text: row.status }
  }

  /** One entry for one thing: a task and the chat that started or follows it are told together. */
  function entries() {
    const rows = state.board?.work?.rows || []
    const taken = new Set()
    const groups = rows.filter(r => !dev(r)).map(job => {
      const tasks = original(job)?.tasks || []
      const own = rows.filter(r => !job.stageLabel && !r.staged && dev(r) && !taken.has(r) && r.phase !== 'dropped' && (!job.closed || r.closed) &&
        (r.workId === job.id || tasks.includes(dev(r))))
      own.forEach(r => taken.add(r))
      return [job, ...own]
    })
    const rank = ['ask', 'look', 'active', 'closed']
    return [...groups, ...rows.filter(r => dev(r) && !taken.has(r)).map(r => [r])].map(rows => {
      const said = rows.map(row => ({ row, ...say(row) }))
      // A chat may rest while the task it started goes on, and a chat at work may be dealing with a task that stopped.
      const on = said.some(s => dev(s.row) && s.place === 'active'), helped = said.some(s => !dev(s.row) && s.row.live === 'working')
      const order = s => s.idle && on || helped && dev(s.row) && s.place === 'look' ? 2.5 : rank.indexOf(s.place)
      const first = said.reduce((a, b) => order(b) < order(a) ? b : a)
      return { ...first, rows, source: rows.map(original).find(Boolean) }
    }).filter(({ row, rows, place, over }) => row.phase !== 'dropped' && (row.reserved || !['reclaimed', 'refused'].includes(row.phase)) &&
      !(place === 'closed' && over && Date.now() - new Date(rows[0].updated) > 7 * 86400000))
      .sort((a, b) => rows.indexOf(a.row) - rows.indexOf(b.row))
  }

  const title = ({ source, rows, row }) => source?.title || rows.find(r => r.about)?.about || row.title
  const titled = task => (found => found ? title(found) : task)(known.find(e => e.rows.some(r => dev(r) === task)))
  const covers = (entry, record) => entry.rows.some(r => same(record, r) || named(record, r))
  /** What the assistant is doing about one record of the board, or the result it handed in. */
  function claim(record) {
    const found = known.filter(e => covers(e, record))
    return found.find(e => e.place !== 'closed') || found.find(e => !e.over && e.row.phase === 'delivered' && shelf.handed[stamp(e)] !== '')
  }
  const chats = about => about ? (state.board.recent || []).filter(chat => chat.about === about && chat.reach) : []
  const stopped = chat => ['waiting', 'blocked'].includes(chat?.live)
  const stamp = ({ row }) => row.id + ' ' + row.updated

  /** What the assistant handed in is about the record as it was then. Once the state or the delivery has moved on, it is
   * no longer said beside it. Runs when the records have just been read from Lark. */
  function settle() {
    known = entries()
    const recent = Object.entries(shelf.handed || {}).filter(([at]) => Date.now() - new Date(at.split(' ')[1]) < 8 * 86400000)
    shelf.handed = Object.fromEntries(recent)
    for (const entry of known.filter(e => e.place === 'closed' && e.row.phase === 'delivered')) {
      const record = state.board.rows.find(row => covers(entry, row)), at = stamp(entry)
      if (!record) continue
      const now = record.state + ' ' + record.basis
      if ((shelf.handed[at] ??= now) !== now) shelf.handed[at] = ''
    }
    store()
  }

  /** A record whose chat stopped for an answer belongs to the person, whatever its own state says. */
  function place() {
    known = entries()
    for (const row of state.board?.rows || []) {
      row.filed ||= row.groups
      row.groups = claim(row)?.place === 'ask' ? { ...row.filed, mine: 'AI 等你回话' } : row.filed
      if (held.has(row.key) && row.groups[state.tab]) row.groups = { ...row.groups, [state.tab]: held.get(row.key) }
    }
  }
  const shown = (entry, tab) => state.board.rows.some(row => row.groups[tab] && covers(entry, row))
  /** Open work that no row of this tab stands for already. */
  // A pickup displayed with its original under AI 在办 keeps its controls inside that row.
  // A local request for a reply or a stopped job always retains its own attention card.
  const onShift = (entry, tickets) => entry.place === 'active' && tickets.some(({ row }) => row && covers(entry, row))
  const activeCards = record => known.filter(e => e.place === 'active' && covers(e, record)).map(card)
  const count = (tickets = []) => known.filter(e => e.place !== 'closed' && !shown(e, 'work') && !onShift(e, tickets)).length +
    (state.board.recent || []).filter(chat => !chat.job && stopped(chat)).length
  /** Chats that a sync could pull the rug from under. */
  const jobs = () => known.filter(e => e.place !== 'closed' && e.rows.some(r => !dev(r))).length

  function take({ work, recent }) {
    state.board.work = work
    state.board.recent = recent
    read = Date.now()
  }

  async function load(message = '') {
    const board = state.board
    busy(true)
    try {
      const reply = await request('work')
      if (board !== state.board) return
      take(reply)
      if (message) tell(message, 'good')
    } catch (error) {
      if (board === state.board) {
        board.work = { ...board.work, stale: true, warnings: ['本机进展未刷新。' + error.message] }
        tell(message + '本机进展没读到，点「刷新进展」再看。', 'warn')
      }
    } finally {
      busy(false)
      if (board === state.board && state.page === 'desk') render()
    }
  }

  /** The person is back at the panel: read this computer again, without a word and without moving anything. */
  async function quiet(background = false) {
    const board = state.board
    if (!board?.work || state.stale || (!background && Date.now() - read < 10000)) return
    read = Date.now()
    const reply = await request('work').catch(() => null)
    if (!reply?.work || board !== state.board || state.stale) return
    const visible = state.page === 'desk' && !state.busy && !dialog.open
    if (!visible && !background) return
    const before = JSON.stringify([board.work.rows, board.recent])
    take(reply)
    if (visible && before !== JSON.stringify([reply.work.rows, reply.recent])) render(true)
  }

  function reclaim(detail, holder) {
    const { item } = detail
    const reason = el('textarea')
    reason.dataset.max = 360
    Object.assign(reason, { rows: 2, placeholder: '例如，在原会话确认已停，原表未提交' })
    reason.setAttribute('aria-label', '你怎么确认的')
    const stopped = checked(item.stage ? '原执行者和开发任务均已停止，我已核对在途结果和回执' : '那个会话已经停了，它做到一半的东西我看过了')
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    stopped.onchange = reason.oninput = () => { error.textContent = '' }
    const commit = button('确认接回', 'primary', async () => {
      if (!stopped.querySelector('input').checked || !reason.value.trim() || tooLong(reason)) {
        error.textContent = tooLong(reason) || (reason.value.trim() ? '还没打勾。' : '写一句你怎么确认的。')
        return
      }
      busy(true)
      try {
        const reply = await request('work-reclaim', { workId: item.id, rev: item.rev, seen: item.stamp, stopped: true,
          confirm: true, evidence: reason.value.trim() })
        close()
        await load(reply.message)
      } catch (e) {
        error.textContent = e.message.includes('详情') ? e.message : e.message + '重新打开详情再收。'
        commit.remove()
      } finally { busy(false) }
    })
    holder.replaceChildren(el('h3', '', '接回这条'), el('p', 'hint', item.stage
      ? '先核对原开发副本和独立查证。接回只结束这条委托，不会停止进程或删除候选。'
      : '没查到会话是不是还在跑。接回后就不再跟它了，要重新交办随时可以。原单不动，会话要停得去它里面停。'),
      el('label', '', '你怎么确认的', reason), stopped, error, el('div', 'tools finish', button('取消', 'secondary', close), commit))
    reason.focus()
  }

  /** The chat is known to have stopped, so there is nothing for the person to vouch for. */
  async function dismiss(row) {
    busy(true)
    try {
      const { item, live } = await request('work-detail', { workId: row.id })
      if (live === 'working') throw new Error('会话还在跑，先回到会话里按停止。')
      if (!live) throw new Error('没查到会话的状态，点「详情」再收。')
      const reply = await request('work-reclaim', { workId: item.id, rev: item.rev, seen: item.stamp, stopped: true, confirm: true,
        evidence: (live === 'closed' ? '会话已关' : '会话已停') + '，本人不再跟' })
      close()
      await load(reply.message)
    } catch (error) {
      close()
      tell(error.message, 'warn')
    } finally { busy(false) }
  }

  function paper(name, text, cls = 'secondary') {
    const sheet = el('textarea', 'work-paper')
    sheet.setAttribute('aria-label', name)
    sheet.readOnly = true
    sheet.value = text
    sheet.setSelectionRange(0, 0)
    const status = el('p', 'hint fill', '可能有本机路径，发给别人前看一眼。')
    status.setAttribute('role', 'status')
    const copy = button('复制' + name, cls, async () => {
      try {
        await navigator.clipboard.writeText(text)
        status.textContent = '已复制。'
      } catch {
        sheet.focus()
        sheet.select()
        status.textContent = '已选中，请用系统复制快捷键。'
      }
    })
    return [sheet, el('div', 'flex', status, copy)]
  }

  function stageDetails(item) {
    const jump = (id, text) => button(text, 'link', () => { close(); return open({ id }) })
    if (item.stageJob) return jump(item.stageJob, '回到原委托')
    if (!item.stage) return null
    return el('details', 'work-raw work-stage', el('summary', '', '分工与回执'),
      item.stage.lines.map(text => {
        const brief = text.replace(/\b([0-9a-f]{12})[0-9a-f]{28}(?:[0-9a-f]{24})?\b/g, '$1')
        const line = el('p', '', brief)
        if (text !== brief) line.title = text
        return line
      }),
      item.stage.links.map(id => jump(id, '查看 ' + id)))
  }

  function slip(row, detail) {
    const { item } = detail
    place()
    const entry = known.find(e => e.rows.includes(row)) || { row, rows: [row], source: original(row) }
    const now = say(row)
    const facts = el('dl', 'work-facts')
    const add = (label, value) => value && facts.append(el('dt', '', label), el('dd', '', value))
    add('负责交回', item.responsible)
    add('阶段', item.stageLabel)
    add('当前经办', item.handler)
    if (row.answer && !now.ended) add('它在问', item.ask)
    else if (item.phase !== 'dispatch') add('最近进展', item.summary)
    if (!now.over && (!item.closed || item.commissionTask || item.stage) && (!dev(row) || item.trial)) add('下一步', item.next)
    if (item.closed) add('结果在', item.evidence)
    const actions = el('div', 'tools finish')
    const holder = el('div', 'form', actions)
    if (!state.stale && !row.closed) {
      const live = detail.live
      if (row.rev && live && live !== 'working' && !item.stage) actions.append(button('不用管了', 'link', () => dismiss(row)))
      if (row.rev && (!live || item.stage && live !== 'working')) actions.append(button('本人接回', 'link', () => reclaim(detail, holder)))
      if (item.drop) actions.append(button('不做了', 'link', () => abandon(row)))
    }
    const go = back(row, 'primary'), reply = !now.ended && answering(row, 'primary')
    actions.append(el('span', 'fill'), button('关闭', 'secondary', close))
    if (reply) actions.append(reply)
    if (go) actions.append(go)
    show(el('div', 'form work-detail', el('h2', '', title(entry)),
      el('p', now.tone, now.text, el('small', 'muted', ' · ' + [row.title !== title(entry) && row.title, when(row.updated)].filter(Boolean).join(' · '))),
      facts.children.length ? facts : null,
      stageDetails(item),
      now.place === 'active' && detail.live === 'working' && el('p', 'hint', '还在跑，要停先回到会话里按停止。'),
      detail.warnings?.length ? el('p', 'warn', detail.warnings.join(' ')) : null,
      el('details', 'work-raw', el('summary', '', '给接手的 AI'), paper('交接单', detail.document)),
      entry.rows.filter(r => r !== row).map(r => button('一起的 ' + r.title, 'link', () => { close(); return open(r) }, '一起的 · ' + r.title)),
      holder))
    dialog.scrollTop = 0
  }

  async function open(row) {
    if (row.upgrade) return upgradeReport(row.upgrade)
    busy(true)
    try {
      const detail = await request('work-detail', { workId: row.id })
      Object.assign(row, detail.item, { live: detail.live ?? row.live })
      busy(false)
      render()
      slip(row, detail)
    } finally { busy(false) }
  }

  async function visit(row) {
    busy(true)
    try {
      const reply = await request('work-open', { workId: row.id })
      close()
      await load(reply.message)
    } catch (error) {
      close()
      tell(error.message, 'warn')
    } finally { busy(false) }
  }
  const back = (row, cls = 'link') => row.reach && !state.stale &&
    button('回到会话 · ' + row.title, cls, () => visit(row), '回到会话')

  const answering = (row, cls = 'link') => row.answer && !state.stale && button('回答它 · ' + row.title, cls, () => answer(row), '回答它')
  /** Sends the words straight to the task that asked. The engine checks them as it does in a terminal. */
  async function answer(row, refused = '') {
    busy(true)
    let detail
    try { detail = await request('work-detail', { workId: row.id }) } finally { busy(false) }
    const { item } = detail
    if (!item.answer) {
      if (refused) return // His words stay in the form, under the reason.
      close()
      return load('它已经不在等你回话了。')
    }
    if (row.ask !== item.ask) {
      row.ask = item.ask
      render()
    }
    const text = el('textarea')
    text.dataset.max = 2000
    const kept = answers.get(row.id)
    Object.assign(text, { rows: 3, value: kept?.text || '', placeholder: '写你的决定，它带着接着做' })
    text.setAttribute('aria-label', '你的决定')
    text.oninput = () => answers.set(row.id, { ask: item.ask, text: text.value })
    const error = el('p', 'error', refused || (kept?.text && kept.ask !== item.ask ? '上面是你答它上一个问题时写的，看过再发。' : ''))
    error.setAttribute('role', 'alert')
    const send = button('告诉它，接着做', 'primary', async () => {
      if (!text.value.trim() || tooLong(text)) {
        error.textContent = tooLong(text) || '写一句你的决定。'
        return text.focus()
      }
      busy(true)
      try {
        const reply = await request('work-answer', { confirm: true, name: dev(row), ask: item.ask, text: text.value })
        answers.delete(row.id)
        close()
        await load(reply.message)
      } catch (reason) {
        error.textContent = reason.message
        // It said no: the same form again, on what it asks now.
        if (reason.sure && !reason.recheck && dialog.open && error.isConnected) await answer(row, reason.message).catch(() => {})
      } finally { busy(false) }
    })
    if (dialog.open) close()
    show(el('div', 'form', el('h2', '', '回答它'),
      el('p', 'hint', [original(row)?.title || row.about, dev(row)].filter(Boolean).join(' · ')), el('p', 'work-ask', item.ask),
      el('label', '', '你的决定', text), error, el('div', 'tools finish', button('取消', 'secondary', close), send)))
    text.focus()
  }

  function abandon(row) {
    const name = original(row)?.title || row.about || dev(row)
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    if (dialog.open) close()
    show(el('div', 'form', el('h2', '', '不做了'), el('p', '', name),
      el('p', 'hint', '从「进行中」收起，不再提醒。分支和文件都留着，以后要做可以重新交办。原单不动。'), error,
      el('div', 'tools finish', button('取消', 'secondary', close), button('不做了', 'primary', async () => {
        busy(true)
        try {
          const reply = await request('work-drop', { confirm: true, name: dev(row) })
          close()
          await load(reply.message)
        } catch (reason) { error.textContent = reason.message } finally { busy(false) }
      }))))
  }

  function summary(work, list) {
    const chunks = ['# ' + state.project.name.replace(/\s+/g, ' ') + ' · 本机进展', '清单读取时间 · ' + when(work.captured || Date.now()), ...work.warnings]
    for (const entry of list) {
      const { row, rows, text, over } = entry
      chunks.push([title(entry), text, assignment(row), when(row.updated)].filter(Boolean).join(' · ') + (row.phase === 'dispatch' ? '' : '\n    ' + row.summary) +
        (over || row.closed || !row.next || dev(row) && !row.trial ? '' : '\n    下一步 · ' + row.next) +
        '\n    ' + [!dev(row) && title(entry) !== row.title && row.title, ...rows.map(r => r.id)].filter(Boolean).join(' · '))
    }
    chunks.push('给接手的 AI · 在当前项目用 ' + work.command + ' show <完整编号> 查原件。以原件为准，结果不明先查，不重做。', work.coverage)
    show(el('div', 'form work-detail', el('h2', '', '进展摘要'), paper('进展摘要', chunks.filter(Boolean).join('\n\n') + '\n', 'primary'),
      el('div', 'tools finish', button('关闭', 'secondary', close))))
  }

  function card(entry) {
    const { row, rows, source, tone, text, over, ended } = entry
    const heading = title(entry)
    const names = rows.map(r => {
      if (dev(r)) return '开发任务' + (r.title === heading ? '' : ' ' + dev(r))
      const who = assignment(r) || (!('handler' in r) && r.title === heading && r.owner)
      return [r.title === heading ? r.kind : r.title, who].filter(Boolean).join(' · ')
    })
    if (source?.ref && !names.some(name => name.includes(source.ref.replace('#', '')))) names.unshift(source.ref)
    const others = rows.filter(r => r !== row && !r.closed).map(r => (dev(r) ? '开发任务' : '会话') + ' · ' + say(r).text)
    const follow = row.id.startsWith('goal:')
    const label = button((follow ? '查看跟进 · ' : '查看交接单 · ') + row.title, 'work-open',
      () => follow ? goals.open(row.id.slice(5)) : open(row),
      el('div', 'work-info', el('strong', 'fill', heading), el('span', tone, text)),
      row.phase !== 'dispatch' && !ended && el('p', row.answer ? 'work-ask cut-long' : 'work-summary', row.answer ? row.ask : row.summary),
      !over && !row.closed && row.next && (!dev(row) || row.trial) && el('p', 'work-summary muted', '下一步 · ' + row.next),
      others.length > 0 && el('p', 'work-summary muted', others.join(' · ')),
      el('div', 'flex', el('small', 'fill', [...names, when(row.updated)].join(' · ')), el('span', 'work-link', '详情', icon('out'))))
    if (follow) label.dataset.free = ''
    const task = rows.find(r => dev(r) && !r.closed)
    const name = task && dev(task)
    const tools = name && !task.trial && !state.stale &&
      state.board.local.some(s => s.startsWith(name) && /^\s+→/.test(s.slice(name.length)))
    const chat = rows.find(r => r.reach)
    const links = [task && !ended && answering(task, 'primary'), chat && back(chat),
      dropping(rows),
      !state.stale && task?.drop && button('不做了 · ' + name, 'link', () => abandon(task), '不做了')].flat().filter(Boolean)
    return el('div', 'job work-entry', label, links.length > 0 && el('div', 'flex work-tools', links), tools && waiting(name),
      tools && taskTools(null, name, !task.answer && !rows.some(r => !dev(r) && !r.closed)))
  }

  function talk(chat) {
    const [text, tone] = { waiting: ['等你回话', 'warn'], blocked: ['等你回话', 'warn'], working: ['正在办', 'blue'], done: ['说完了', 'muted'] }[chat.live] ||
      [chat.reach ? '' : '没确认开成', 'warn']
    return el('div', 'job work-entry work-chat', el('div', 'work-info', el('strong', 'fill cut', chat.title), el('span', tone, text)),
      el('div', 'flex', el('small', 'fill', chat.kind + ' · ' + when(chat.at)), back(chat)))
  }

  /** The entries and chats that go by the words in the search field. */
  const found = (tickets = []) => ({
    entries: known.filter(e => !onShift(e, tickets)).filter(({ rows, source, text }) => hit(source?.title, source?.ref, text, ...rows.flatMap(r =>
      [r.title, r.about, r.id, r.status, r.summary, r.owner, r.responsible, r.kind, r.next, r.commissionTask, r.stageTask, r.stageLabel]))),
    talks: (state.board.recent || []).filter(chat => !chat.job && hit(chat.title, chat.kind))
  })

  function renderList(list, query, tickets) {
    const work = state.board.work
    if (!work) {
      list.append(goals.entry())
      return 0
    }
    const { entries, talks } = found(tickets)
    const bar = el('div', 'tools work-bar', el('strong', 'fill', '本机工作'),
      !query && !entries.some(e => e.row.id.startsWith('goal:')) && goals.entry(),
      button('刷新本机进展', 'link', () => load(), icon('refresh'), '刷新进展'),
      entries.length > 0 && button('查看进展摘要', 'link', () => summary(work, entries), '进展摘要'))
    list.append(bar)
    for (const msg of work.warnings) list.append(el('p', 'work-alert warn', msg))
    if (!work.unavailable) {
      list.append(el('details', 'work-scope',
        el('summary', '', '这里能看到哪些'),
        el('p', '', '这台电脑上、这个项目里的委托、开发任务和本机跟进。目标和持续职责要回到发起时的工作区查看。'),
        el('p', '', '自己在终端里开的会话，它登记过才会出现。'),
        work.legacy && el('p', '', '这个项目的 Hive 引擎是旧版，有的进展记不全，更新引擎后就好。')))
    }
    const at = name => entries.filter(e => e.place === name).map(card)
    for (const [label, batch] of [['等你回话', [...at('ask'), ...talks.filter(stopped).map(talk)]], ['要看一眼', at('look')], ['在办和等待', at('active')],
      ['近七天交件', at('closed')], ['最近开的会话', talks.filter(chat => !stopped(chat)).map(talk)]]) {
      if (batch.length) list.append(group(label, batch, Boolean(query)))
    }
    return entries.length + talks.length
  }

  function notice(list) {
    const work = state.board.work
    if (!work) return
    const asks = known.filter(e => e.place === 'ask' && !shown(e, 'mine')).length +
      (state.board.recent || []).filter(chat => !chat.job && stopped(chat)).length
    const looks = known.filter(e => e.place === 'look').length
    if (!asks && !looks && !work.warnings.length) return
    list.append(button('查看本机待核工作', 'work-alert work-notice', () => {
      state.tab = 'work'
      state.searching = false
      state.query = ''
      render()
      list.scrollTop = 0
    }, icon('activity'), el('span', 'fill', [asks && asks + ' 件等你回话', looks && looks + ' 件要看一眼'].filter(Boolean).join(' · ') || '本机进度未读全'), '查看进展'))
  }

  /** A word in front of a folded row, so that nobody has to open it to see who has it. */
  function mark(record) {
    const entry = claim(record)
    // What it handed in is news beside a record that waits for his look. Anywhere else it reads as if the work were done.
    if (!entry || entry.place === 'closed' && !['待确认', '待测试', '待验收'].includes(record.state)) return
    const text = entry.place === 'closed' ? 'AI 已交回' : entry.place !== 'active' ? 'AI 停住了'
      : { waiting: 'AI 在等条件', stopped: 'AI 已暂停', quota: 'AI 等额度' }[entry.row.phase] || 'AI 在办'
    return el('span', 'work-mark ' + (entry.place === 'closed' ? 'good' : entry.place === 'active' ? 'blue' : 'warn'), text + ' · ')
  }
  const asks = record => claim(record)?.place === 'ask' || stopped(chats(record.workId)[0])

  const spoken = chat => when(chat.at) + (chat.kind === '讨论' ? ' 讨论过' : ' 查过进度')
  const handed = ({ row }) => 'AI ' + when(row.updated) + ' 交回：' + row.summary
  /** The same thing in an open row, with the way back to the chat. */
  function strip(record) {
    const entry = claim(record)
    if (!entry) {
      const [chat] = chats(record.workId)
      const waits = stopped(chat)
      return chat ? el('div', 'work-strip', el('p', waits ? 'warn' : 'muted', (waits ? '等你回话 · ' : '') + spoken(chat)),
        el('div', 'flex', back(chat, waits ? 'primary' : 'link'))) : null
    }
    const { row, rows, place, tone, text } = entry
    const chat = rows.find(r => r.reach), task = rows.find(r => r.answer)
    const cls = place === 'ask' ? 'primary' : 'link'
    const reply = task && answering(task, cls), go = chat && back(chat, reply ? 'link' : cls)
    const read = button('查看已有委托', 'link', () => open(row), place === 'closed' ? '看结果' : '看详情')
    return el('div', 'work-strip', place === 'closed' ? el('p', 'work-summary', handed(entry))
      : el('p', 'work-summary', el('span', tone, text), row.phase === 'dispatch' ? '' : ' · ' + row.summary),
    el('div', 'flex', reply, go, (place === 'closed' || !go && !reply) && read, dropping(rows)))
  }
  /** A chat that is closed has nothing left to stop, so one click clears it away. */
  const dropping = rows => state.stale ? [] : rows.filter(r => r.rev && !r.closed && !r.stageLabel && r.live === 'closed')
    .map(r => button('不用管了 · ' + r.title, 'link', () => dismiss(r), '不用管了'))

  /** What to know before acting on a record: the assistant still has it, or has already answered. */
  function hint(record) {
    const entry = record && claim(record)
    if (!entry) return null
    if (entry.place === 'closed') return el('p', 'work-strip', handed(entry))
    return el('p', 'warn', entry.place === 'ask' ? 'AI 停在那等你回话，这条还没办完。'
      : entry.rows.every(r => r.live === 'closed') ? '上次那个会话关了，没交回。'
      : entry.place === 'active' && entry.row.phase !== 'stopped' ? 'AI 还在办这条，要停先回到会话里按停止。' : 'AI 接了这条，还没交回。')
  }
  function earlier(about) {
    const [chat] = chats(about)
    return chat ? el('div', 'flex work-strip', el('span', 'fill', spoken(chat) + '，可以接着说'), back(chat)) : null
  }
  const matches = tickets => Object.values(found(tickets)).flat().length
  return { load, quiet, matches, renderList, activeCards, notice, checked, linked, open, place, settle, count, jobs, mark, asks, strip, hint, earlier, titled }
}
