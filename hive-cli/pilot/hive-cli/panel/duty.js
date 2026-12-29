// The shift and the Lark board load independently. The header stays mounted across board
// refreshes. Only changes in the subjects it tracks need to regroup the list.
window.hiveDuty = ({ state, el, icon, external, request, show, dialog, filter, changed }) => {
  const node = el('section', 'duty')
  node.setAttribute('aria-label', '自动值守')
  const paces = [5, 10, 15, 20, 30]
  const broken = '开班会话已关' // How the engine says that nobody ended it: the chat holding it is gone.
  const drafts = new Map() // Answers not sent yet, by project and number. Only sending one clears it.
  const expanded = new Set() // Findings with no Lark row have no board expansion key.
  // A web address, a PR of this repository by its number, or a document on this Mac: the same ones the worker opens.
  const names = /(https:\/\/[^\s<>「」。，、）]+|\bPR #\d+|(?<![A-Za-z0-9_.~/-])(?:\/|\.\.\/)[^\s，。；：、「」（）`]+\.(?:md|txt|html?|pdf|docx?|xlsx?|pptx?|csv|json|png|jpe?g))(?![\w.])/giu
  let data, error = '', busy = false, open = false, table = false, lapsed = false, note, timer, at = 0, seen, held = ''

  let generation = 0, previousInbox = ''
  const day = value => new Date(value).toDateString()
  function clock(value) {
    const time = new Date(value).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
    const away = Math.round((new Date(day(value)) - new Date(day(Date.now()))) / 86400000)
    return ({ 0: '', 1: '明天 ', '-1': '昨天 ' }[away] ?? (new Date(value).getMonth() + 1) + '-' + new Date(value).getDate() + ' ') + time
  }
  const until = () => '到' + clock(data.until * 1000).replace(/^\d/, ' $&')
  // A plain button. The shared one goes quiet while the board is loading, and this strip must not.
  function link(text, go, label = text) {
    const b = el('button', 'link', text)
    b.type = 'button'
    b.setAttribute('aria-label', label)
    b.onclick = go
    return b
  }

  /** A link, and under it how it went. */
  function trying(text, go, ...more) {
    const said = el('span', 'duty-said')
    const b = link(text, async () => {
      b.disabled = true
      said.textContent = await go().then(reply => reply.message || '', reason => reason.message)
      b.disabled = false
    })
    b.append(...more)
    return [b, said]
  }
  const back = () => data.reach ? trying('回到会话', () => request('duty-back')) : []

  function words(text, label) {
    return clean(text.replace(/^\d{4}-(\d\d-\d\d)T(\d\d:\d\d)\S* · /, '$1 $2 · ').replace(/^待本人决定 · /, '等你决定 · ')).split(names).flatMap((part, i) => {
        if (i % 2 === 0) return part
        if (part.startsWith('https://')) return external(part.replace(/^.*\/pull\/(\d+)$/, 'PR #$1'), part)
        if (part.startsWith('PR #')) return data.pulls ? external(part, data.pulls + part.slice(4)) : part
        return trying(label || part.split('/').at(-1), () => request('duty-file', { path: part }), icon('out'))
      })
  }

  /** What was handed over: a document and a line about it, or the whole text, of which the first lines show. */
  function result(item) {
    const body = el('p', 'duty-ask', words(item.result, '看成果'))
    if (item.result.length < 260) return [body]
    body.classList.add('duty-long')
    const more = link('看全文', () => { body.classList.remove('duty-long'); more.remove() })
    return [body, more]
  }

  /** Where an open question is answered. The words stay until they are sent, whatever is drawn again meanwhile. */
  function answer(ask, immediate = false) {
    if (ask.said) return el('p', 'muted', '你答过了，等它停下来就照办。')
    if (!data.active && !data.carries) return ''
    const project = state.project?.key, id = JSON.stringify([project, ask.key, ask.question])
    const box = el('div', 'duty-answer')
    function write() {
      const input = el('textarea'), why = el('p', 'bad'), send = el('button', 'primary', '发给值守员')
      Object.assign(input, { rows: 2, maxLength: 1000, placeholder: '照平常说话写，比如「选 A」', value: drafts.get(id) || '' })
      input.setAttribute('aria-label', '回答 ' + ask.key.replace(':', ' '))
      input.oninput = () => { drafts.set(id, input.value); send.disabled = !input.value.trim() }
      send.type = 'button'
      send.disabled = !input.value.trim()
      send.onclick = async () => {
        send.disabled = input.disabled = true
        why.textContent = ''
        const reply = await request('duty-answer', { confirm: true, number: ask.key, question: ask.question, text: input.value }).catch(reason => reason)
        if (reply instanceof Error) {
          send.disabled = input.disabled = false
          why.textContent = reply.message
          return
        }
        drafts.delete(id)
        box.replaceChildren(el('p', 'muted', '记下了：' + input.value.trim().replace(/。$/, '') + '。' + (reply.duty?.active ? '值守员看到就照办。' : '下次打开自动值守就照办。')))
        if (project !== state.project?.key || busy) return
        generation++ // A read started before the answer must not put the question back.
        data = reply.duty
        note = { text: data?.active ? '已答复，值班员会按你的答复继续。' : '已保存答复，下次开班接着处理。' }
        error = ''
        at = Date.now()
        draw()
      }
      box.dataset.open = ask.key // Until the row or the report is opened again, a redraw leaves this alone.
      box.replaceChildren(input, why, send)
      return input
    }
    if (immediate || drafts.get(id)) write()
    else box.append(link('回答', () => write().focus()))
    return box
  }

  /** Asks the worker, showing `guess` meanwhile and what was there before when it fails. True when it went through.
   * A reply about a project that is no longer open is dropped, and so is one that a click has overtaken. */
  async function ask(op, args, guess) {
    const key = state.project?.key, before = data, reads = op === 'duty', ticket = ++generation
    if (!reads) {
      busy = true
      data = { ...data, ...guess }
      draw()
    }
    const reply = await request(op, args).catch(reason => reason)
    if (!reads) busy = false
    if (key !== state.project?.key) return reads || load()
    if (busy || ticket !== generation) return
    lapsed = reply.recheck // The page has already said so, in one line for all of it.
    error = reply instanceof Error && !lapsed ? reply.message : ''
    data = reply instanceof Error ? before : reply.duty
    at = Date.now()
    draw()
    clearTimeout(timer)
    if (data) timer = setTimeout(load, data.starting ? 5000 : data.active || data.busy ? 60000 : 600000)
    return !error && !lapsed
  }
  /** wrote: something of the project has just been written here, so the shift looks at the table again. */
  function load(wrote) {
    if (seen !== state.project?.key) {
      seen = state.project?.key
      expanded.clear()
      open = false
      data = undefined
      note = undefined
      error = ''
      table = false
      draw()
    }
    if (!busy) return ask('duty', { scan: wrote === true && !!data?.active })
  }
  /** Another project is picked and nothing of it may run yet, so there is nothing to say about its shifts either. */
  function clear() {
    generation++
    clearTimeout(timer)
    expanded.clear()
    data = note = undefined
    error = ''
    lapsed = true
    draw()
  }
  window.addEventListener('focus', () => { if (state.project && !state.stale && Date.now() - at > 20000) load() })

  async function flip(on) {
    note = undefined
    const working = data.busy, writing = data.decisions?.filter(item => item.action === 'assisting').length
    if (on) return ask('duty-begin', { confirm: true }, { starting: true, stuck: '', why: '' })
    if (!await ask('duty-end', { confirm: true }, { active: false })) return
    note = { text: '已交班。' + (working ? '正在做的 ' + working + ' 件停在下一个检查点，代码留着' + (data.carries ? '，下次打开接着做。' : '。') : '') +
      (writing ? '助理写到一半的 ' + writing + ' 件，下次打开接着交。' : '') }
    draw()
  }
  async function change(level, back = false) {
    const before = data.level, working = data.busy
    note = undefined
    if (!await ask('duty-level', { confirm: true, level }, { level })) return
    note = { text: (back ? '已撤销，回到 L' : '已切到 L') + level + (data.projectDelivery || data.active ? '，马上生效。' : '，开班就照它办。') +
      (level < (before || 1) && working ? '它自己接的停在下一个检查点，代码留着。' : ''), from: back ? 0 : before }
    draw()
  }

  /** Two to five choices in one bar, in the look of the tabs. */
  function bar(label, name, options, value, go) {
    const set = el('div', 'segments')
    set.setAttribute('role', 'radiogroup')
    set.setAttribute('aria-label', label)
    for (const [id, text, title] of options) {
      const input = el('input')
      Object.assign(input, { type: 'radio', name, value: id, checked: id === value, disabled: busy })
      input.setAttribute('aria-label', title || text)
      input.onchange = () => go(id)
      const option = el('label', '', input, el('span', '', text))
      if (title) option.title = title
      set.append(option)
    }
    return el('div', 'duty-pick', el('span', 'muted', label), set)
  }

  // The report is a record of events. The desk counts subjects, not lines, log entries or
  // suggestions that have not been taken up yet. A question takes precedence over active work.
  const empty = () => ({ mine: [], work: [], done: [] })
  let inbox = empty()
  function reportItems(title) {
    const items = []
    for (const line of data.report?.find(section => section.title === title)?.lines || []) {
      if (items.length && line.startsWith('  ')) items.at(-1).push(line.trimStart())
      else items.push([line])
    }
    return items
  }

  // A managed project may still have the preceding bridge. Its handover has the verified
  // instructions and its decisions have the actual pickups. Never infer them from 'assist'.
  function previous(lines) {
    const groups = empty()
    for (const [index, [first]] of lines.entries()) {
      if (/^\d+ 条需求等你认下 · /.test(first)) {
        for (const key of first.match(/NO\.\d+/g) || []) groups.mine.push({ key, label: '待认下需求' })
        continue
      }
      const key = first.match(/^(?:[^·]{1,12} · )?((?:NO\.|bug:|DB-|R-|DY-|pr:)\d+)\b/)?.[1] || ''
      const label = key && !first.startsWith(key) ? first.split(' · ')[0] : '待核实'
      groups.mine.push({ key, label, entries: [index] })
    }
    for (const d of data.decisions || []) {
      if (['working', 'assisting'].includes(d.action)) groups.work.push(d)
      if (d.action === 'delivered') groups.done.push(d)
    }
    // Older bridges include these receipts only in the report. Ignore notes and chat prompts.
    const labels = { 值守员代回: '已回复', 审批人: '已审查', 值守员定: '已作决定', 助理交付: '助理已交成果' }
    for (const [line] of [...reportItems('做了什么'), ...reportItems('替你定了')]) {
      const receipt = line.match(/^\d{4}-\d\d-\d\dT\S+ · ((?:NO\.|bug:|DB-|R-|DY-|pr:)\d+)\s*(.*?) · (值守员代回|审批人|值守员定|助理交付)(?: · (.*))?$/)
      if (receipt) groups.done.push({ key: receipt[1], title: receipt[2], label: labels[receipt[3]], detail: receipt[4] })
    }
    return groups
  }

  function collect() {
    const next = empty()
    if (!data || error || lapsed || seen !== state.project?.key) return next
    const lines = reportItems('要你做的')
    const indexed = data.activity || previous(lines)
    const decisions = new Map((data.decisions || []).map(d => [d.key, d]))
    const asks = new Map((data.questions || []).filter(q => !q.said).map(q => [q.key, q]))
    const used = new Map()
    const add = (lane, item) => {
      const key = item.key, d = decisions.get(key), ask = asks.get(key)
      const reasons = (item.entries || []).flatMap(i => lines[i] || [])
      if (key && used.has(key)) {
        if (lane === 'mine') used.get(key).reasons.push(...reasons)
        return
      }
      const entry = { ...item, lane, ask, reasons, decision: d, fingerprint: item.fingerprint || d?.fingerprint,
        title: item.title || d?.title, label: ask ? d?.label || '等你决定' : item.label || d?.label }
      if (key) used.set(key, entry)
      next[lane].push(entry)
    }
    for (const item of indexed.mine || []) add('mine', item)
    for (const [key] of asks) if (!used.has(key)) add('mine', { key })
    next.mine.sort((a, b) => Number(!!b.ask) - Number(!!a.ask))
    for (const lane of ['work', 'done']) for (const item of indexed[lane] || []) add(lane, item)
    return next
  }

  // A changed original may keep a question or receipt, but never attach one by a non-unique
  // number. A PR and a Bug with the same number are different things.
  const ref = row => row.ref?.replace(/^#/, 'bug:')
  // Each successful board read replaces the rows array. Use the same lookup for the
  // priority list and for the inline hints on ordinary rows, including in other tabs.
  const originals = new WeakMap()
  function lookup(rows) {
    if (originals.has(rows)) return originals.get(rows)
    const byId = new Map(), byPrint = new Map()
    for (const row of rows) {
      const key = ref(row)
      if (key) byId.set(key, byId.has(key) ? null : row)
      if (row.fingerprint) byPrint.set(row.fingerprint, byPrint.has(row.fingerprint) ? null : row)
    }
    const find = item => {
      const exact = byPrint.get(item.fingerprint)
      return exact && ref(exact) === item.key ? exact : byId.get(item.key)
    }
    originals.set(rows, find)
    return find
  }
  function match(rows) {
    const find = lookup(rows)
    const paired = item => ({ item, row: find(item) })
    return { mine: inbox.mine.map(paired), work: inbox.work.map(paired) }
  }

  const question = item => item.ask && (item.decision?.question || item.ask.question)
  const clean = text => text.replace(/ · 问题号 \w+|（问题号 \w+）/g, '').replace(/^待本人决定 · /, '').replace(/\bbug:(?=\d)/g, 'bug ')
  function subject(item, row) {
    const reason = item.reasons[0] || ''
    const title = item.key && reason.includes(item.key) && reason.split(item.key)[1].split(' · ')[0].trim()
    return question(item)?.split('\n')[0] || row?.title || item.title || title || clean(reason || item.key || item.label)
  }
  function summary(item, row) {
    const source = row ? '飞书 ' + row.ref : item.key?.startsWith('pr:') ? 'PR #' + item.key.slice(3) : '值班发现' + (item.key ? ' ' + clean(item.key) : '')
    const label = item.ask ? data.active ? '值班提问' : '留给下一班' : item.lane === 'work' && !data.active ? '待接续' : item.label
    const action = item.ask && (data.active || data.carries) ? '回答' : item.lane === 'work' ? '进度' : item.ask ? '查看' : '核实'
    return [el('div', 'fill', el('span', 'title', subject(item, row)),
      el('small', 'cut', el('span', row ? 'blue' : 'warn', source), label && ' · ' + label)),
    el('span', 'duty-action' + (action === '回答' ? ' reply' : ''), action)]
  }
  function matches(item, hit) {
    return hit(item.key, item.key?.replace(/^bug:/, '#'), item.title, item.label, question(item),
      item.decision?.reason, ...item.reasons, item.ask ? '值班提问' : '值班发现', item.lane === 'mine' ? '值班转来' : 'AI 在办')
  }
  function detail(item, row) {
    const part = el('div', 'duty-mark duty-detail')
    const d = item.decision
    if (item.ask) {
      // The title of the open row already shows the whole first line.
      const options = question(item).split('\n').slice(1).join('\n').trim()
      if (d?.label && d.label !== '等你决定') part.append(el('strong', '', d.label))
      if (options) part.append(el('p', 'duty-ask', words(options)))
      if (!data.active && !data.carries) part.append(el('p', 'muted', '打开自动值守后可答复。'))
      else part.append(answer(item.ask, true))
    } else {
      if (d?.result) part.append(...result(d), el('div', 'muted', '依据　' + d.evidence))
      else if (!item.reasons.length && d?.reason) part.append(el('p', '', words(d.reason)))
    }
    for (const reason of item.reasons) {
      if (!item.ask || !reason.includes('问题号 ')) part.append(el('p', '', words(reason)))
    }
    if (row && item.ask) part.append(el('p', 'muted', '飞书原单 · ' + row.title))
    if (!row || data.reach) part.append(el('div', 'tools', back(), link(data.active ? '本班记录' : '交班报告', read)))
    return part
  }
  function unlinked(item) {
    const article = el('article', 'item duty-item')
    const id = JSON.stringify([item.lane, item.key, item.ask?.id || subject(item)])
    const line = link('', () => toggle(!expanded.has(id)), [item.key, subject(item)].filter(Boolean).join(' '))
    function toggle(show) {
      article.classList.toggle('open', show)
      line.setAttribute('aria-expanded', String(show))
      if (show) {
        expanded.add(id)
        article.append(el('div', 'details', detail(item)))
      } else {
        expanded.delete(id)
        article.lastChild.remove()
      }
    }
    line.className = 'summary'
    line.setAttribute('aria-expanded', 'false')
    line.append(...summary(item))
    article.append(line)
    if (expanded.has(id)) toggle(true)
    return article
  }

  function receipts() {
    const close = el('button', 'icon', icon('close'))
    close.type = 'button'
    close.setAttribute('aria-label', '关闭')
    close.onclick = () => dialog.close()
    show(el('div', 'form duty-report', el('div', 'bar', el('h2', 'fill', '已处理 · ' + inbox.done.length), close),
      inbox.done.map(item => el('section', '', el('h3', '', words([item.key, item.title].filter(Boolean).join(' '))),
        el('p', 'muted', item.label), ...(item.decision?.result ? result(item.decision) : item.detail ? [el('p', '', words(item.detail))] : []))),
      link('查看完整记录', read)))
  }

  function line() {
    if (error && !data) return el('div', 'flex duty-line', el('strong', 'fill', '值班状态没读到'), link('重读', load))
    if (data === undefined) return el('div', 'flex duty-line muted', '自动值守', '正在读…')
    if (!data) return el('div', 'flex duty-line muted', '自动值守', el('span', 'cut', '这个项目的 Hive 还没有，升级后可用'))
    const input = el('input')
    const on = data.active || data.starting
    Object.assign(input, { type: 'checkbox', name: 'duty', checked: on, disabled: busy || data.starting })
    input.setAttribute('role', 'switch')
    input.setAttribute('aria-label', '自动值守')
    input.onchange = () => flip(input.checked)
    const level = data.levels?.length && (!data.active || data.level) ? 'L' + (data.level || 1) : ''
    const how = level ? [level, data.levels[(data.level || 1) - 1]?.name].filter(Boolean).join(' ') : data.levels?.length ? '照原来的授权' : ''
    const report = data.active ? '本班记录' : data.began || data.report?.length || inbox.mine.length ? '交班报告' : ''
    const status = data.starting ? '正在开班' : data.active ? '值班中' : data.stuck ? '开班未成功'
      : !data.ended && data.why === broken ? '值班中断' : report ? '已交班' : '自动值守'
    const latest = data.active ? data.read ? clock(data.read) + ' 已巡查' : '等待首次巡查' : data.ended ? clock(data.ended) + ' 交班' : ''
    const subtitle = [latest, data.active && data.until ? '值' + until() : data.every && '每 ' + data.every + ' 分钟',
      data.active && data.mode === 'assisted' && '协同', data.projectDelivery && '值守与自主等级'].filter(Boolean).join(' · ')
    const more = el('button', 'duty-more', el('strong', '', status), level && el('span', 'duty-grade', level), icon(open ? 'up' : 'down'))
    more.type = 'button'
    more.title = how
    more.setAttribute('aria-expanded', String(open))
    more.setAttribute('aria-label', (open ? '收起' : '展开') + '值守设置 · ' + [status, how, subtitle].filter(Boolean).join(' · '))
    more.onclick = () => { open = !open; draw() }
    return el('div', 'flex duty-line',
      el('span', 'duty-signal ' + (data.active ? 'good' : 'muted'), icon('activity')),
      el('div', 'fill', more, subtitle && el('small', 'cut', subtitle)),
      report && link(report, read), el('label', 'switch', input, el('span')))
  }

  const workLabel = () => data?.active ? 'AI 在办' : '待接续'
  function stats() {
    if (!data || error || lapsed || data.starting) return
    const { mine, work, done } = inbox
    if (!data.active && !mine.length && !work.length && !done.length) return
    const count = (id, items, title) => {
      const b = link('', () => id === 'done' ? receipts() : filter(id), title + ' ' + items.length + ' 件')
      b.className = 'duty-count ' + id
      b.append(el('strong', '', items.length), title)
      b.dataset.lane = id
      if (id !== 'done') b.setAttribute('aria-pressed', String(state.dutyFilter === id))
      b.disabled = !items.length || !state.board && id !== 'done'
      return b
    }
    return el('div', 'duty-stats' + (mine.length ? '' : ' calm'),
      mine.length ? count('mine', mine, '等我决定') : el('span', 'duty-clear',
        !data.active ? '无需决定' : data.failed || !data.read ? '待巡查' : data.asks ? '等你回话' : '无需介入'),
      count('work', work, workLabel()), count('done', done, '已处理'))
  }

  /** The one thing worth a line right now. Trouble first, then what the last click did. */
  function word() {
    if (error) return el('p', 'bad', error)
    if (!data) return
    const said = data.said ? '它说：' + data.said : ''
    if (data.stuck) {
      const why = { waiting: '没开成班，会话停下来等你。', blocked: '没开成班，会话停下来等你。', done: '没开成班，会话已经停了。',
        closed: '没开成班，那个会话关了。' }[data.stuck] || '几分钟了还没开成班。'
      const [go, went] = back()
      return el('p', 'warn', why + (data.stuck === 'closed' ? '再打开开关试一次。' : said || (go ? '' : '去 Orca 里看那个会话。')), go,
        link('知道了', () => ask('duty-end', { confirm: true })), went)
    }
    if (data.starting) return el('p', 'muted', '正在后台开一个会话来值班，约一分钟。要停，等开好再关。')
    if (!data.active && !data.ended && data.why === broken) {
      return el('p', 'warn', '值班断了，那个会话关了。' + (data.report?.length ? '先看右边的交班报告，再打开开关接着值。' : '打开开关接着值。'), link('知道了', () => ask('duty-end', { confirm: true })))
    }
    if (data.asks) return el('p', 'warn', '值班会话在等你。' + said, back())
    if (data.active && data.failed) return el('p', 'warn', '飞书没读到，会自动再试。' + data.failed)
    const quiet = data.active && Math.floor((Date.now() - Date.parse(data.read || data.began)) / 60000)
    // A chat in the middle of something looks later than it was told to.
    if (quiet > Math.max(40, 2 * data.every + 10) * (data.working ? 3 : 1)) return el('p', 'warn', quiet + ' 分钟没看表了，去值班会话里看一眼。', back())
    if (data.projectStale) return el('p', 'warn', '项目委托设置待核，已暂停新交付。请核对原工作区和授权。')
    if (data.broken) return el('p', 'warn', '等级记录读不出，先按 L1 办。重新点一级就好。')
    if (note) return el('p', 'muted', note.text, note.from ? link('撤销', () => change(note.from, true)) : '')
  }

  // Rows and duty refresh independently. Match the entire original so an edit clears stale advice.
  // A question or receipt can outlive a row edit if the number still identifies just that row.
  const markers = new WeakMap(), byOriginal = new Map(), byNumber = new Map()
  function paint(marker) {
    const row = markers.get(marker)
    if (!row) return // The inline duty detail is owned by the list.
    const candidate = !error && seen === state.project?.key && (byOriginal.get(row.fingerprint) || byNumber.get(ref(row)))
    const item = candidate && state.board && lookup(state.board.rows)(candidate) === row ? candidate : null
    if (marker.querySelector('[data-open]')) return // Something is being typed here, or was just sent.
    marker.hidden = !item
    marker.replaceChildren()
    if (!item) return
    if (marker.tagName === 'SPAN') marker.append(item.label + ' · ')
    else {
      const ask = item.question && data.questions?.find(ask => ask.key === item.key)
      marker.append(el('strong', '', item.label), '　', ...(ask ? words(item.question) : item.result ? [] : words(item.reason)))
      if (ask) marker.append(answer(ask))
      if (item.result) marker.append(...result(item), el('div', 'muted', '依据　' + item.evidence))
    }
  }
  function marker(row, detail = false) {
    const part = el(detail ? 'div' : 'span', 'duty-mark')
    markers.set(part, row)
    paint(part)
    return part
  }

  function body() {
    const parts = []
    if (data.levels?.length) {
      parts.push(bar('多久看一次', 'duty-every', [...new Set([...paces, data.every])].sort((a, b) => a - b).map(n => [n, n + ' 分钟', '每 ' + n + ' 分钟']),
        data.every, every => { note = undefined; ask('duty-every', { confirm: true, every }, { every }) }))
      parts.push(bar(data.projectDelivery ? '项目自主等级' : '放手到', 'duty-level', data.levels.map(({ name }, i) => [i + 1, 'L' + (i + 1), 'L' + (i + 1) + ' ' + name]),
        data.active ? data.level : data.level || 1, level => change(level)))
      const more = link(table ? '收起说明' : '五级说明', () => { table = !table; draw() })
      more.setAttribute('aria-expanded', String(table))
      parts.push(el('div', 'flex duty-say', el('span', 'fill', data.active && !data.level
        ? '这一班照原来的授权办。点一级，就改成按等级。' : data.levels[(data.level || 1) - 1]?.say), more))
      if (data.projectDelivery) {
        parts.push(el('p', 'muted', data.projectStale
          ? '本机授权或项目原件待核。暂停新的自主交付，先核对发起检出和范围。'
          : (data.level || 1) >= 3
          ? '当前项目可自行完成已确认需求，独立测试和复核后只交本机候选。改档会停止旧授权下的后续动作。'
          : '自主开发已暂停。旧委托不会因调高等级而重新启动。'))
      }
      if ((data.level || 1) >= 3) {
        const enabled = !data.active || data.mode === 'autonomous' && !data.readonly
        const hint = !data.assistant ? '助理自动接手需要 Hive 15.23 或更新版本，并重新开班。'
          : enabled ? '助理会判断归你一人的待办和调研。能独立完成的交本地成果，需你决定的单独列出。'
            : '本班只读或协同值守，助理不自动接手。'
        parts.push(el('p', 'muted', hint))
      }
      if (table) parts.push(levels())
    } else {
      parts.push(el('p', 'muted', (state.project?.branch || '当前工作区') + ' 使用 Hive ' + (data.version || '旧版') + '，每 15 分钟检查一次。自定义间隔和 L1–L5 需要此分支升级到 Hive 15.21 或更高版本。'))
    }
    if (!data.active) {
      parts.push(el('p', 'muted', '打开就一直值，关掉开关才停。那个会话关了、电脑重启，也会停。'))
    } else {
      const next = data.next * 1000 > Date.now() && '下次 ' + clock(data.next * 1000)
      parts.push(el('p', 'muted', [data.read ? '上次看表 ' + clock(data.read) : '还没看过表', next, data.busy ? '在做 ' + data.busy + ' 件' : ''].filter(Boolean).join(' · ')))
      const counts = ['assist', 'assisting', 'delivered'].map(action => data.decisions?.filter(item => item.action === action).length || 0)
      if (counts.some(Boolean)) parts.push(link('助理待判断 ' + counts[0] + ' · 办理中 ' + counts[1] + ' · 已交成果 ' + counts[2], read))
      if (data.order?.length > 1) {
        parts.push(el('p', 'muted', '先做哪件'), el('ol', 'duty-order', data.order.map(item =>
          el('li', '', item.key.replace(/^bug:/, 'bug ') + ' ' + item.title, item.why && el('small', '', ' ' + item.why)))))
      }
    }
    return parts
  }

  function levels() {
    const head = el('tr', '', ['', '谁找活', '怎么做谁定'].map(text => el('th', '', text)))
    return el('div', 'duty-levels', el('table', '', head, data.levels.map(({ name, work, way }, i) =>
      el('tr', data.level === i + 1 ? 'now' : '', el('td', '', 'L' + (i + 1) + ' ' + name), el('td', '', work), el('td', '', way)))),
    [['它自己接的', data.projectDelivery
      ? '已确认的本版需求，L2 先出方案，L3 起在授权范围内选做法，只交本机候选。L4 和 L5 也不扩大交付权限。'
      : 'L2 起处理归你一人的本版小 bug 和只问你的提问。已确认、验收齐全且前置已交付的本版需求，L2 先出方案，L3 起可做到提 PR，合 PR 归你。'],
      ...(data.assistant ? [['助理接手', 'L3 起自动值守会判断归你一人的待办和调研。只交本地成果，不改原单、不代签。']] : []),
      ['测和验', data.projectDelivery
        ? '独立审查、项目检查和原场景实测通过后，再对照原话验收。原范围最多返工一次，结果放在「进行中」。'
        : 'L2 起，你合了 PR，它请没做过这条的 AI 测，测过再请另一个 AI 对着你的原话验。没过的退回给你。'],
      ['每一级都问你', '改目标、范围和验收标准，业务规则，接受已知缺陷，真实客户资料和权限，删了找不回的，花钱，对外发送。'],
      ['调低', '你点名批过的照做，它自己接的停在下一个检查点，代码留着。']].map(([title, text]) =>
      el('p', 'hint', el('strong', '', title + '　'), text)))
  }

  function read() {
    const close = el('button', 'icon', icon('close'))
    Object.assign(close, { type: 'button', title: '关闭', onclick: () => dialog.close() })
    close.setAttribute('aria-label', '关闭')
    const { decisions = [], questions = [], report = [], notes = [] } = data
    const picked = decisions.filter(item => ['assist', 'assisting', 'deferred'].includes(item.action))
    const info = [data.began && clock(data.began) + ' 开班', data.active ? data.until && '值' + until() : data.why === broken ? '断了，那个会话关了'
      : (data.ended || data.until) && clock(data.ended || data.until * 1000) + (data.ended ? ' 交班' : ' 到点'), (data.active || data.why === broken) && data.read && '上次看表 ' + clock(data.read)]
    const extra = questions.filter(q => !report.some(section => section.lines.some(line => line.includes('问题号 ' + q.id))))
    show(el('div', 'form duty-report', el('div', 'bar', el('h2', 'fill', data.active ? '本班进展' : '交班报告'), close),
      el('p', 'hint', info.filter(Boolean).join(' · ')),
      notes.map(text => el('p', 'hint warn', text)),
      el('p', 'hint', questions.length ? data.active ? '问你的，在下面直接答，或回到会话里说。'
        : data.carries ? '没回的，在下面直接答，或回到那个会话里说也行。' : '没回的带到下一班，打开开关再回。'
        : data.active && report.some(({ lines }) => lines.some(line => line.startsWith('可以请你批'))) ? '要你批的，去值班会话里说一声。' : '', back()),
      extra.map(q => el('section', '', el('h3', '', clean(q.key)), el('p', 'duty-ask', words(q.question)), answer(q))),
      picked?.length ? el('section', '', el('h3', '', '助理接手情况'),
        el('ul', '', picked.map(item => el('li', '', item.label + ' · ' + [item.key, item.title].filter(Boolean).join(' '),
          item.reason && el('small', '', words(item.reason)))))) : '',
      report.length ? report.map(({ title, lines }) => {
        const items = []
        const row = (key, action) => decisions.find(row => row.key === key && row.action === action)
        const name = item => el('strong', '', words([item.key, item.title].join(' ')))
        let whole // This item is shown from its own record. What is indented under it says the same.
        for (const text of lines) {
          if (!text.startsWith('  ')) {
            whole = row(/^此前交付 · | · 助理交付 · /.test(text) && text.match(/(?:NO\.|DB-|DY-)\d+/)?.[0], 'delivered')
            items.push(whole ? el('li', '', name(whole), ' · ' + whole.label, result(whole)) : el('li', '', words(text)))
          } else if (!whole) items.at(-1)?.append(el('small', '', words(text.trim())))
          const ask = questions.find(ask => ask.id && ask.id === text.match(/问题号 (\w+)/)?.[1])
          const asked = ask && row(ask.key, 'ask')
          if (asked) items.at(-1)?.replaceChildren(name(asked), el('p', 'duty-ask', words(asked.question)), answer(ask))
          else if (ask) items.at(-1)?.append(answer(ask))
        }
        const list = el('ul', '', items)
        const count = title === '要你做的' ? data.activity?.mine?.length ?? items.length : items.length
        return title === '查到没动的' ? el('details', '', el('summary', '', title + ' ' + items.length), list)
          : el('section', '', el('h3', '', title + ' ' + count), list)
      }) : !extra.length && !picked.length && el('p', 'muted', '还没有动作。')))
  }

  // The board can arrive after the duty response. Enabling filters does not rebuild the header.
  function sync() {
    for (const b of node.querySelectorAll('[data-lane][aria-pressed]')) {
      const lane = b.dataset.lane
      b.disabled = !state.board || !inbox[lane].length
      b.setAttribute('aria-pressed', String(state.dutyFilter === lane))
    }
  }

  function draw() {
    // Keep the keyboard where it was, also past the moment the control is switched off to save.
    const now = document.activeElement
    if (node.contains(now)) held = now.name ? '[name="' + now.name + '"]' + (now.type === 'radio' ? ':checked' : '') : now.matches('.duty-more') ? '.duty-more' : now.dataset.lane ? '[data-lane="' + now.dataset.lane + '"]' : ''
    else if (now !== document.body) held = ''
    byOriginal.clear()
    byNumber.clear()
    for (const item of data?.decisions || []) {
      if (item.fingerprint) byOriginal.set(item.fingerprint, item)
      if (['ask', 'delivered', 'working'].includes(item.action)) byNumber.set(item.key, item)
    }
    for (const part of document.querySelectorAll('.duty-mark')) paint(part)
    inbox = collect()
    node.hidden = lapsed && !data
    node.classList.toggle('available', Boolean(data))
    node.replaceChildren(...[line(), stats(), word(), open && data && el('div', 'duty-body', body())].filter(Boolean))
    if (held) node.querySelector(held)?.focus({ preventScroll: true })
    const signature = JSON.stringify([inbox, data?.active, data?.carries])
    if (previousInbox !== signature) {
      previousInbox = signature
      if (state.dutyFilter && !inbox[state.dutyFilter].length) state.dutyFilter = ''
      if (state.board && state.page === 'desk') changed()
    }
  }

  function deliveryHint() {
    if (!data?.projectDelivery || seen !== state.project?.key || error) return ''
    if (data.projectStale) return '原授权或工作区待核，已暂停交付。'
    if (data.level < 3) return '当前等级不自动开发已确认的需求。'
    return '助理核对原单后自行安排开发、独立审查和测试。只交本机候选，不更新原单、不合并。'
  }

  /** What a confirmed need of this version leads to, by what the shift takes up by itself. */
  function startHint() {
    const does = seen === state.project?.key && !error && { start: '前置都做完的本版需求，它会接着开工。', plan: '它会先拟方案来问你，你点头才开工。' }[data?.takes]
    return does ? '自动值守开着' + (data.level ? '（L' + data.level + '）' : '') + '，' + does : ''
  }
  const confirmHint = row => '认下需求，状态改为已确认' + (row.owner ? '' : '，负责人写成你') + '。' + (startHint() || '不会启动开发。')

  return { node, load, clear, sync, workLabel, marker, match, matches, summary, detail, unlinked, deliveryHint, startHint, confirmHint }
}
