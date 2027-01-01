// Each click re-reads its original. Work text is always plain, including links and commands.
window.hiveWork = ({ state, list, shut, foldUp, makeRoom, steady, el, button, glyph, icon, group, hit, tooLong, request, show, dialog, busy, tell, render, taskTools, waiting, shelf, store, goals, flow, duty, upgradeReport, shiftTicket }) => {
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

  const same = (original, row) => row.id === original.workId || !!row.sourceId && row.sourceId === original.workId ||
    !!original.workRow && original.workRow === row.workRow ||
    !!row.flow && row.records?.some(id => id.startsWith('night:') && shiftTicket?.(original.ref, original.fingerprint)?.id === id)
  const named = (original, row) => !!dev(row) && !!original.tasks?.includes(dev(row))

  function linked(original) {
    const owner = known.find(e => e.row.flow && !e.row.closed && covers(e, original))
    if (owner) return owner.row
    const found = (state.board.work?.rows || []).filter(r =>
      (!r.closed || r.reserved) && same(original, r) || !r.closed && named(original, r))
    return found.find(r => r.flow) || found[0]
  }

  /** The record behind a row, also when it is finished and no longer on the board. */
  function original(row) {
    const { originals, rows = [], recent = [] } = state.board
    return originals?.[row.id] || rows.find(r => same(r, row) || named(r, row)) || recent.find(chat => chat.job === row.id)
  }

  /** What a row says and where it goes. How its chat is doing right now beats the last note about it. */
  function say(row) {
    const source = original(row), { live, phase } = row
    if (row.flow) return { place: row.closed ? 'closed' : row.attention ? 'ask' : 'active',
      tone: row.closed ? phase === 'delivered' ? 'good' : 'muted' : row.attention ? 'warn' : 'blue', text: row.status }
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
    if (row.closed) return row.attention || row.reserved && !['reclaimed', 'refused'].includes(phase) ? { place: 'look', tone: 'warn', text: row.status } : { place: 'closed', tone: 'good', text: row.status }
    if (['waiting', 'blocked'].includes(live)) return { place: 'ask', tone: 'warn', text: '等你回话', over: phase !== 'decision' }
    if (phase === 'uncertain') return { place: 'ask', tone: 'warn', text: row.status }
    if (live === 'working') return { place: 'active', tone: 'blue', text: '正在办', over: true }
    if (phase === 'decision' || row.answer) return { place: 'ask', tone: 'warn', text: '等你回话' }
    if (['dispatch', 'doing'].includes(phase) && ['done', 'closed'].includes(live)) {
      return { place: 'look', tone: 'warn', text: live === 'done' ? '这轮说完了，去看看' : '会话关了，没交回', over: true, idle: true }
    }
    return { place: row.attention ? 'look' : 'active', tone: row.attention ? 'warn' : 'blue', text: row.status }
  }

  /** One entry for one thing: a task and the chat that started or follows it are told together. */
  function entries() {
    const all = state.board?.work?.rows || []
    const rows = flow?.present ? all.map(flow.present) : all
    const taken = new Set()
    const owners = new Map()
    for (const w of rows.filter(r => r.flow && !['cancelled', 'archived'].includes(r.phase))) {
      for (const ref of w.records || []) {
        const row = rows.find(r => r.id === ref)
        if (!row || w.closed && (!row.closed || row.attention) || w.cycles?.[ref] && w.cycles[ref] !== (row.cycle || row.rev?.split('.')[0])) continue
        if (!owners.has(row) || !w.closed) owners.set(row, w)
      }
    }
    const groups = rows.filter(r => !dev(r) && !owners.has(r)).map(job => {
      const tasks = original(job)?.tasks || []
      const own = rows.filter(r => owners.get(r) === job || !owners.has(r) &&
        !job.stageLabel && !r.staged && dev(r) && !taken.has(r) && r.phase !== 'dropped' && (!job.closed || r.closed) &&
        (r.workId === job.id || r.workId && r.workId === job.sourceId || tasks.includes(dev(r))))
      own.forEach(r => taken.add(r))
      return [job, ...own]
    })
    const rank = ['ask', 'look', 'active', 'closed']
    return [...groups, ...rows.filter(r => dev(r) && !taken.has(r)).map(r => [r])].map(rows => {
      const said = rows.map(row => ({ row, ...say(row) }))
      if (said[0].row.flow) {
        const first = said[0]
        const pending = said.slice(1).find(s => s.place === 'ask' || s.place === 'look' && s.row.attention)
        if (pending && !first.row.closed) Object.assign(first, { place: 'ask', tone: 'warn', text: pending.text, pending: pending.row })
        return { ...first, rows, source: rows.map(original).find(Boolean) }
      }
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
    return found.find(e => e.row.flow && e.place !== 'closed') || found.find(e => e.place !== 'closed') ||
      found.find(e => !e.over && e.row.phase === 'delivered' && shelf.handed[stamp(e)] !== '')
  }
  const pending = record => known.find(e => e.row.flow && e.place === 'ask' && covers(e, record))
  const attention = () => known.filter(e => !e.row.closed && (e.row.attention || e.pending))
    .map(e => e.pending ? { ...e.row, status: e.text } : e.row)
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

  // A raw, self-managed item stays in the person's inbox, even when its Feishu
  // status is 进行中. A hand-off has exactly one home for its entire lifetime.
  const live = e => e && e.place !== 'closed' && e.row.phase !== 'draft'
  function place() {
    known = entries()
    const raw = state.board?.rows || []
    // A verified original and its shift question belong to the same live hand-off.
    for (const { row, item } of duty.match(raw).mine) {
      if (!row || !item.ask) continue
      const owner = claim(row)
      if (!live(owner)) continue
      ;(owner.questions ||= []).push({ row, item })
      if (duty.answerable(item) && !owner.row.attention && !owner.pending) {
        Object.assign(owner, { place: 'ask', tone: 'warn', text: '待决策', pending: item })
      }
    }
    for (const row of raw) {
      row.filed ||= row.groups
      const { mine, sent, work, version, results } = row.filed
      const active = live(claim(row))
      const discovery = state.board.flowPolicy?.discovery && !active && flow.finding(row)
      const groups = {}
      if (version) groups.version = version
      if (results || row.history) groups.results = '飞书原单'
      if (!row.history && !active) {
        const theirs = row.kind === 'Bug' && row.state === '待验收' && mine === '待复测' && row.by && row.by !== state.board.actor
        if (theirs) groups.sent = '等对方验收'
        else if (sent === '等我确认') groups.mine = sent
        else if (mine || discovery || work && !['等对方确认', '等前置'].includes(work)) groups.mine = mine || discovery || work
        else if (sent || work) groups.sent = sent || work
      }
      row.finding = discovery || ''
      row.groups = groups
    }
  }
  const activeCards = record => known.filter(e => live(e) && covers(e, record)).map(card)
  const delivered = e => e.place === 'closed' && !e.ended && ['delivered', 'merged'].includes(e.row.phase)
  const feedback = e => e.place === 'ask' || e.place === 'look'
  const lane = e => e.place === 'closed' ? 'results' : e.row.phase === 'draft' ? 'drafts' : 'work'
  const rows = (tab, search = false) => known.filter(e => lane(e) === tab && (!search || matchEntry(e)))
  const count = tab => rows(tab).length + (tab === 'drafts' ? flow.saved().length : 0)
  const waitingCount = () => rows('work').filter(feedback).length
  /** Chats that a sync could pull the rug from under. */
  const jobs = () => known.filter(e => e.place !== 'closed' && e.rows.some(r => !dev(r))).length

  function take({ work, recent, flowPolicy, notebook }) {
    if (notebook && !(state.board.notebook?.version > notebook.version)) state.board.notebook = notebook
    state.board.work = work
    if (flowPolicy) state.board.flowPolicy = flowPolicy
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
        tell(message + '本机进展没读到，点「刷新」再看。', 'warn')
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
    const before = JSON.stringify([board.work.rows, board.recent, board.flowPolicy, board.notebook?.version, board.notebook?.issue])
    take(reply)
    if (visible && before !== JSON.stringify([board.work.rows, board.recent, board.flowPolicy, board.notebook?.version, board.notebook?.issue])) render(true)
  }

  function reclaim(detail, holder, leave) {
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
        settled(item.id)
        await load(reply.message)
      } catch (e) {
        error.textContent = e.message.includes('详情') ? e.message : e.message + '重新打开详情再收。'
        commit.remove()
        if (inside.has(item.id)) inside.get(item.id).spent = true
      } finally { busy(false) }
    })
    holder.replaceChildren(el('h3', '', '接回这条'), el('p', 'hint', item.stage
      ? '先核对原开发副本和独立查证。接回只结束这条委托，不会停止进程或删除候选。'
      : '没查到会话是不是还在跑。接回后就不再跟它了，要重新交办随时可以。原单不动，会话要停得去它里面停。'),
      el('label', '', '你怎么确认的', reason), stopped, error, el('div', 'tools finish', button('取消', 'secondary', leave), commit))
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
      settled(row.id)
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

  function slip(row, detail, host) {
    const { item } = detail
    place()
    const entry = known.find(e => e.rows.includes(row)) || { row, rows: [row], source: original(row) }
    const now = say(row)
    const facts = el('dl', 'work-facts')
    const add = (label, value) => value && facts.append(el('dt', '', label), el('dd', '', value))
    const result = delivered({ row: item, ...now })
    if (result) {
      add('交付结果', item.summary)
      add('结果在', item.evidence)
    }
    add('负责交回', item.responsible)
    add('阶段', item.stageLabel)
    add('当前经办', item.handler)
    if (row.answer && !now.ended) add('它在问', item.ask)
    else if (!result && item.phase !== 'dispatch') add('最近进展', item.summary)
    if (!now.over && (!item.closed || item.commissionTask || item.stage) && (!dev(row) || item.trial)) add('下一步', item.next)
    if (item.closed && !result) add('结果在', item.evidence)
    if (!item.closed && !now.ended) add('阶段依据', item.evidence)
    const actions = el('div', 'tools finish')
    const holder = el('div', 'form', actions)
    if (!state.stale && !row.closed) {
      if (state.board.flowPolicy && !entry.row.flow && !item.staged && !state.project?.taskCopy) {
        actions.append(button('用 Work 跟进', 'secondary', () => flow.create({ record: item })))
      }
      const live = detail.live
      if (row.rev && live && live !== 'working' && !item.stage) actions.append(button('不用管了', 'link', () => dismiss(row)))
      if (row.rev && (!live || item.stage && live !== 'working')) actions.append(button('本人接回', 'link', () => reclaim(detail, holder, host ? host.reload : close)))
      if (item.drop) actions.append(button('不做了', 'link', () => abandon(row)))
    }
    // On the desk the card has these two itself.
    const go = !host && back(row, 'primary'), reply = !host && !now.ended && answering(row, 'primary')
    if (!host) actions.append(el('span', 'fill'), button('关闭', 'secondary', close))
    if (reply) actions.append(reply)
    if (go) actions.append(go)
    const body = el('div', 'form work-detail', !host && el('h2', '', title(entry)),
      el('p', now.tone, now.text, el('small', 'muted', ' · ' + [row.title !== title(entry) && row.title, when(row.updated)].filter(Boolean).join(' · '))),
      questions(entry), facts.children.length ? facts : null,
      stageDetails(item),
      now.place === 'active' && detail.live === 'working' && el('p', 'hint', '还在跑，要停先回到会话里按停止。'),
      detail.warnings?.length ? el('p', 'warn', detail.warnings.join(' ')) : null,
      item.details?.length > 0 && el('details', 'work-raw work-history',
        el('summary', '', '办理记录'), item.details.map(line => el('p', '', line))),
      el('details', 'work-raw', el('summary', '', '给接手的 AI'), paper('交接单', detail.document)),
      entry.rows.filter(r => r !== row).map(r => button('一起的 ' + r.title, 'link', () => { close(); return open(r) }, '一起的 · ' + r.title)),
      (!host || actions.childElementCount > 0) && holder)
    if (host) return body
    show(body)
    dialog.scrollTop = 0
  }

  function questions(entry) {
    return (entry?.questions || []).map(({ row, item }) => el('section', 'flow-box flow-grid',
      duty.answerable(item) && el('strong', '', duty.subject(item, row)), duty.detail(item, row, true)))
  }

  // A card unfolds in its place, like a row of the board. What stands in it outlives a redraw, and so does an answer half written.
  const unfolded = new Set(), inside = new Map()
  const told = ({ row, text, questions }) => JSON.stringify([row.rev, row.updated, row.phase, row.status, row.live, row.summary, row.ask, row.next,
    row.done, row.count, row.inFlight, row.attention, row.closed, text, questions?.map(q => q.item), row.phase === 'draft' && state.board.flowPolicy?.revision,
    (state.board.recent || []).filter(chat => chat.currentWork === row.id).map(chat => chat.live && chat.live === 'closed')])
  const worth = field => ['checkbox', 'radio'].includes(field.type) ? field.checked : field.value
  const typed = body => new Map([...body.querySelectorAll('textarea, input, select')].map(field => [field, worth(field)]))
  /** What stands in a field is not what stood in it then. One that has gone since, as an answer that was sent, held nothing back. */
  const changed = (body, then, but) => [...typed(body)].some(([field, value]) => !field.readOnly && !(but && field.matches(but)) &&
    value !== (then.has(field) ? then.get(field) : ['checkbox', 'radio'].includes(field.type) ? field.defaultChecked : field.defaultValue))
  const typing = body => body.contains(document.activeElement) && document.activeElement.matches('textarea, input, select') && document.activeElement
  /** He is at one of its fields, or left something in them since it was read. */
  const unsent = ({ body, blank }) => typing(body) || !!blank && changed(body, blank)
  const later = kept => { kept.news.textContent = '有新进展，刷新后可看' }
  /** What was done in it changed the record. It is read again, or folds when nothing more is asked of him. */
  function settled(id, stay) {
    if (stay) return Object.assign(inside.get(id) || {}, { told: '' })
    unfolded.delete(id)
    inside.delete(id)
  }
  function fold() {
    for (const kept of inside.values()) kept.turn = null // What is still being read belongs to the project he left.
    unfolded.clear()
    inside.clear()
  }
  async function toggle(row) {
    const node = shown(row), line = node.querySelector('.work-open')
    if (unfolded.delete(row.id)) {
      const kept = inside.get(row.id)
      if (kept.spent || !unsent(kept)) inside.delete(row.id)
      return foldUp(node, line, kept.body)
    }
    unfolded.add(row.id)
    await fill(node, row.id)
    if (unfolded.has(row.id)) makeRoom(node, line)
  }
  const shown = row => state.page === 'desk' && [...list.querySelectorAll('.work-entry')].find(node => node.dataset.row === row.id)
  function fill(node, id) {
    const entry = known.find(e => e.row.id === id), { row } = entry, now = told(entry)
    node.classList.add('open')
    node.querySelector('.work-open').setAttribute('aria-expanded', 'true')
    let kept = inside.get(id)
    if (!kept) inside.set(id, kept = { body: el('div', 'details work-fold', el('p', 'muted fold-wait', '正在读取进展…')) })
    node.append(kept.body)
    if (kept.told === now) return kept.reading
    if (kept.told && unsent(kept)) return void later(kept)
    kept.told = now
    return kept.reading = readInto(kept, entry)
  }
  async function readInto(kept, entry) {
    const { row } = entry, { body } = kept, turn = kept.turn = {}, was = say(row).text, had = typed(body), at = typing(body)
    const reload = () => {
      kept.told = ''
      const node = shown(row)
      return node && fill(node, row.id)
    }
    const host = { reload, settle: stay => settled(row.id, stay), title: entry.pending ? '' : row.phase === 'decision' && row.next || row.title }
    let content
    try {
      if (row.flow) content = await flow.open(row, entry.rows, questions(entry), host)
      else {
        const detail = await request('work-detail', { workId: row.id })
        if (kept.turn !== turn) return
        Object.assign(row, detail.item, { live: detail.live ?? row.live })
        content = slip(row, detail, host)
        kept.told = told(known.find(e => e.row === row) || entry)
      }
    } catch (error) {
      content = el('p', 'warn', error.message)
      if (kept.turn === turn) kept.told = ''
    }
    if (kept.turn !== turn) return
    // He began to write while it was read. His words stay, and the news waits for him.
    if (kept.news && (changed(body, had) || typing(body) && typing(body) !== at)) {
      kept.told ||= told(entry) // Or the next redraw would read it again, over his words.
      return later(kept)
    }
    // The page he had turned to and the parts he had open stay so.
    const pane = body.querySelector('.work-panes [aria-pressed=true]')?.textContent
    const parts = [...body.querySelectorAll('details[open] > summary')].map(line => line.textContent)
    for (const line of content.querySelectorAll('summary')) if (parts.includes(line.textContent)) line.parentNode.open = true
    if (pane) [...content.querySelectorAll('.work-panes button')].find(tab => tab.textContent === pane)?.onclick()
    const held = body.contains(document.activeElement)
    kept.news = el('small', 'fill')
    let sure = false
    body.oninput = () => { sure = false }
    const renew = () => {
      if (sure || !changed(body, kept.blank, '[data-saved]')) return (host.renew || reload)()
      sure = true
      kept.news.textContent = '有没提交的内容，再点一次才刷新'
    }
    steady(() => body.replaceChildren(content, el('div', 'flex fold-foot',
      glyph('刷新详情', 'refresh', renew), kept.news, shut(() => toggle(row)))))
    kept.blank = typed(body)
    if (held) body.parentNode?.querySelector('.work-open').focus({ preventScroll: true })
    if (state.busy) busy(true)
    if (!row.flow && state.page === 'desk' && say(row).text !== was) render(true)
  }

  async function open(row) {
    const node = shown(row)
    if (node?.querySelector('.work-open[aria-expanded]')) {
      close()
      for (let hid; (hid = node.closest('[hidden]'));) hid.closest('.group').querySelector('.group-name').click()
      if (!unfolded.has(row.id)) await toggle(row)
      node.scrollIntoView({ block: 'nearest' })
      return node.querySelector('.work-open').focus({ preventScroll: true })
    }
    if (row.flow) {
      place()
      const entry = known.find(e => e.row.id === row.id)
      return flow.open(row, entry?.rows, questions(entry))
    }
    if (row.id.startsWith('goal:')) return goals.open(row.id.slice(5))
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
      el('p', 'hint', '从「助理在办」收起，不再提醒。分支和文件都留着，以后要做可以重新交办。原单不动。'), error,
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
    if (list.some(entry => entry.row.flow) && work.flowCommand) {
      chunks.push('查 W- 委托 · 在当前项目用 ' + work.flowCommand + ' show <完整编号>。')
    }
    if (list.some(entry => !entry.row.flow) && work.command) {
      chunks.push('查原任务 · 在当前项目用 ' + work.command + ' show <完整编号>。')
    }
    chunks.push('给接手的 AI · 以原件为准，结果不明先查，不重做。', work.coverage)
    show(el('div', 'form work-detail', el('h2', '', '进展摘要'), paper('进展摘要', chunks.filter(Boolean).join('\n\n') + '\n', 'primary'),
      el('div', 'tools finish', button('关闭', 'secondary', close))))
  }

  function card(entry) {
    const { row, rows, source, tone, text, over, ended } = entry
    if (row.flow) {
      const next = entry.pending
      return foldable(flow.card(next && !row.attention ? { ...row, status: text, attention: true, phase: next.ask?.question ? 'decision' : row.phase,
        next: next.ask?.question || next.ask || next.next || next.summary } : row, source, () => toggle(row)), row)
    }
    const heading = title(entry)
    const result = delivered(entry)
    const by = [source?.ref, row.stageLabel, assignment(row) || row.kind].filter(Boolean)
    const others = rows.filter(r => r !== row && !r.closed).map(r => (dev(r) ? '开发任务' : '会话') + ' · ' + say(r).text)
    const follow = row.id.startsWith('goal:'), away = follow || row.upgrade // These two have a window of their own.
    const label = button((follow ? '查看跟进 · ' : '查看交接单 · ') + row.title, 'work-open',
      () => away ? open(row) : toggle(row),
      el('div', 'work-info', el('strong', 'fill', heading), el('span', tone, text)),
      row.phase !== 'dispatch' && !ended && el('p', row.answer ? 'work-ask cut-long' : 'work-summary', row.answer ? row.ask : row.summary),
      !over && !row.closed && row.next && (!dev(row) || row.trial) && (!row.summary || entry.place !== 'active') &&
        el('p', 'work-summary muted', '下一步 · ' + row.next),
      others.length > 0 && el('p', 'work-summary muted', others.join(' · ')),
      el('div', 'flex', el('small', 'fill', [...by, when(row.updated)].join(' · ')),
        el('span', 'work-link', result ? '看成果' : '详情', icon(away ? 'out' : 'right'))))
    if (follow) label.dataset.free = ''
    const task = rows.find(r => dev(r) && !r.closed)
    const name = task && dev(task)
    const tools = name && !task.trial && !state.stale &&
      state.board.local.some(s => s.startsWith(name) && /^\s+→/.test(s.slice(name.length)))
    const chat = rows.find(r => r.reach)
    const links = [task && !ended && answering(task, 'primary'), chat && back(chat),
      dropping(rows),
      !state.stale && task?.drop && button('不做了 · ' + name, 'link', () => abandon(task), '不做了')].flat().filter(Boolean)
    const node = el('div', 'job work-entry', label, links.length > 0 && el('div', 'flex work-tools', links), tools && waiting(name),
      tools && taskTools(null, name, !task.answer && !rows.some(r => !dev(r) && !r.closed)))
    node.dataset.row = row.id
    return away ? node : foldable(node, row)
  }
  function foldable(node, row) {
    const line = node.querySelector('.work-open')
    line.setAttribute('aria-expanded', 'false')
    line.dataset.free = '' // It only shows more.
    if (unfolded.has(row.id)) fill(node, row.id)
    return node
  }

  function talk(chat) {
    const [text, tone] = { waiting: ['等你回话', 'warn'], blocked: ['等你回话', 'warn'], working: ['正在办', 'blue'], done: ['说完了', 'muted'] }[chat.live] ||
      [chat.reach ? '' : '没确认开成', 'warn']
    const row = state.board.rows.find(r => r.workId && r.workId === chat.about) || flow.fromNote(chat.about)
    const existing = (state.board.work?.rows || []).find(w => w.flow && w.id === chat.currentWork) || row && linked(row)
    const assign = state.board.flowPolicy && !chat.job && !chat.unsure && !state.project.taskCopy &&
      button(existing ? '查看已有委托' : '转为 Work', 'link', () => existing ? open(existing) :
        flow.create({ row, text: row || chat.blank ? '' : chat.title, material: chat.blank ? '' : '讨论主题 · ' + chat.title, discussion: chat }))
    return el('div', 'job work-entry work-chat', el('div', 'work-info', el('strong', 'fill cut', chat.title), el('span', tone, text)),
      el('div', 'tools', el('small', 'fill', chat.kind + ' · ' + when(chat.at)), assign, back(chat)))
  }

  /** The entries and chats that go by the words in the search field. */
  const matchEntry = ({ rows, source, text, questions }) => hit(...(questions || []).map(q => q.item.ask?.question), source?.title, source?.ref, text, ...rows.flatMap(r =>
    [r.title, r.about, r.id, r.status, r.summary, r.owner, r.responsible, r.handler, r.kind, r.next, r.commissionTask, r.stageTask, r.stageLabel]))
  function renderList(list, query, extra = [], pickups = []) {
    const { tab, board: { work } } = state
    const items = rows(tab, !!query)
    if (tab === 'drafts') {
      const notes = flow.saved(query ? hit : undefined)
      if (notes.length) list.append(group('待交办', notes.map(flow.draftCard), !!query))
      if (items.length) list.append(group('已编号草稿', items.map(card), !!query))
      return notes.length + items.length
    }
    if (tab !== 'work' && tab !== 'results') return 0
    if (!work) list.append(el('p', 'warn', '还没读到本机进度，请刷新。'))
    for (const msg of work?.warnings || []) list.append(el('p', 'work-alert warn', msg))
    if (tab === 'results') {
      const results = items.filter(delivered), history = items.filter(e => !delivered(e))
      if (results.length) list.append(group('已交付', results.map(card), !!query))
      if (history.length) list.append(group('其他结束记录', history.map(card), !!query))
      return items.length
    }
    const groups = { 助理反馈: [...extra], 进行中: [...pickups], 等待外部: [] }
    for (const e of items) {
      const key = feedback(e) ? '助理反馈' : ['tracking', 'waiting', 'quota'].includes(e.row.phase) ? '等待外部' : '进行中'
      groups[key].push(card(e))
    }
    let count = 0
    for (const [name, batch] of Object.entries(groups)) {
      if (!batch.length || state.liveFilter && state.liveFilter !== name) continue
      count += batch.length
      const section = group(name, batch, !!query || !!state.liveFilter)
      section.classList.toggle('answers', name === '助理反馈')
      list.append(section)
    }
    return count
  }

  // Conversations can be revisited or converted into a Work. Opening one alone never counts as a hand-off.
  const discussions = () => (state.board.recent || []).filter(chat => !chat.job)
  function history() {
    const items = discussions()
    const container = el('div', 'form work-detail', el('div', 'flex', el('h2', 'fill', '最近讨论'), button('关闭', 'link', close)),
      el('p', 'hint', '在原会话里继续讨论。确定要交办时，把结论补到 Work 中。'),
      items.length ? items.map(talk) : el('p', 'empty', '还没有从这个项目发起过讨论。'))
    show(container)
  }
  function recap() {
    const { work } = state.board
    if (work) summary(work, known.filter(e => lane(e) !== 'drafts'))
  }
  /** A word in front of a folded row, so that nobody has to open it to see who has it. */
  function mark(record) {
    const entry = claim(record)
    if (record.finding) return el('span', 'warn', record.finding + ' · ')
    if (entry?.row.flow && entry.place !== 'closed') return el('span', entry.tone, entry.text + ' · ')
    // What it handed in is news beside a record that waits for his look. Anywhere else it reads as if the work were done.
    if (!entry || entry.place === 'closed' && !['待确认', '待测试', '待验收'].includes(record.state)) return
    const text = entry.place === 'closed' ? 'AI 已交回' : entry.place !== 'active' ? 'AI 停住了'
      : { waiting: 'AI 在等条件', stopped: 'AI 已暂停', quota: 'AI 等额度' }[entry.row.phase] || 'AI 在办'
    return el('span', 'work-mark ' + (entry.place === 'closed' ? 'good' : entry.place === 'active' ? 'blue' : 'warn'), text + ' · ')
  }
  const asks = record => {
    const entry = claim(record)
    return !entry?.row?.flow && (entry?.place === 'ask' || stopped(chats(record.workId)[0]))
  }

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
    const next = row.flow && { acceptance: '看交件', decision: '去答复', review: '核对方案', draft: '继续草稿', uncertain: '核实', source: '核对原单', external: '核对原执行' }[row.phase]
    const read = button('查看已有委托', next ? 'primary' : 'link', () => open(row), next || (place === 'closed' ? '看结果' : '看详情'))
    const detail = entry.pending?.ask?.question || entry.pending?.ask || entry.pending?.next || row.flow && place === 'ask' && row.next || row.summary
    const step = row.flow && place === 'ask' && row.count
      ? el('span', 'muted', 'Work · 已交回 ' + row.done + '/' + row.count + ' 步') : el('span', tone, text)
    return el('div', 'work-strip', place === 'closed' ? el('p', 'work-summary', handed(entry))
      : el('p', 'work-summary', step, row.phase === 'dispatch' || !detail || detail === text ? '' : ' · ' + detail),
    el('div', 'flex', reply, go, (row.flow || place === 'closed' || !go && !reply) && read, dropping(rows)))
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
  return { fold, owns: row => live(claim(row)), load, quiet, rows, discussions, history, recap, waitingCount, renderList, activeCards, checked, linked, pending, attention, open, place, settle, count, jobs, mark, asks, strip, hint, earlier, titled }
}
