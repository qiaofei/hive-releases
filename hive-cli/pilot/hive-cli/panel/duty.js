// The shift and the Lark board load independently. The header stays mounted across board
// refreshes. Only changes in the subjects it tracks need to regroup the list.
window.hiveDuty = ({ state, el, icon, external, request, show, dialog, configure, patrol, shut, changed, follow = () => '' }) => {
  const node = el('section', 'duty')
  node.setAttribute('aria-label', '自动值守')
  const broken = '开班会话已关' // How the engine says that nobody ended it: the chat holding it is gone.
  const drafts = new Map() // Answers not sent yet, by project and number. Only sending one clears it.
  const editors = new WeakMap(), sending = new Set()
  const expanded = new Set() // Findings with no Lark row have no board expansion key.
  // A web address, a PR of this repository by its number, or a document on this Mac: the same ones the worker opens.
  const names = /(https:\/\/[^\s<>「」。，、）]+|\bPR #\d+|(?<![A-Za-z0-9_.~/-])(?:\/|\.\.\/)[^\s，。；：、「」（）`]+\.(?:md|txt|html?|pdf|docx?|xlsx?|pptx?|csv|json|png|jpe?g))(?![\w.])/giu
  let data, error = '', busy = false, lapsed = false, note, timer, at = 0, seen, held = ''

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
  const firstScan = () => data?.unified && data.active && !data.read && !data.failed

  function words(text, label) {
    return clean(text.replace(/^\d{4}-(\d\d-\d\d)T(\d\d:\d\d)\S* · /, '$1 $2 · ').replace(/^待本人决定 · /, '等你决定 · ')).split(names).flatMap((part, i) => {
        if (i % 2 === 0) return part
        if (part.startsWith('https://')) return external(part.replace(/^.*\/pull\/(\d+)$/, 'PR #$1'), part)
        if (part.startsWith('PR #')) return data.pulls ? external(part, data.pulls + part.slice(4)) : part
        return trying(label || part.split('/').at(-1), () => request('duty-file', { path: part }), icon('out'))
      })
  }

  /** What was handed over: a document and a line about it, or the whole text, of which the first lines show. */
  function result(item, offer = true) {
    const body = el('p', 'duty-ask', words(item.result, '看成果'))
    if (item.result.length < 260) return [body, offer ? follow(item) : '']
    body.classList.add('duty-long')
    const more = link('看全文', () => { body.classList.remove('duty-long'); more.remove() })
    return [body, more, offer ? follow(item) : '']
  }

  /** Where an open question is answered. The words stay until they are sent, whatever is drawn again meanwhile. */
  function answer(ask, immediate = false) {
    if (ask.said) return el('p', 'muted', '你答过了，等它停下来就照办。')
    if (!data.active && !data.carries) return ''
    const project = state.project?.key, id = JSON.stringify([project, ask.key, ask.question])
    const box = el('div', 'duty-answer')
    // The report and the original can be open together. Mirror the draft and
    // the pending request across mounted editors without retaining old rows.
    function update(problem = '', receipt = '') {
      for (const node of document.querySelectorAll('.duty-answer')) {
        const other = editors.get(node)
        if (other?.id !== id) continue
        if (receipt) {
          node.replaceChildren(el('p', 'muted', receipt))
          editors.delete(node)
        } else other.sync?.(problem)
      }
    }
    const editor = { id }
    editors.set(box, editor)
    function write() {
      const input = el('textarea'), why = el('p', 'bad'), send = el('button', 'primary', '发给项目助理')
      Object.assign(input, { rows: 2, maxLength: 1000, placeholder: '照平常说话写，比如「选 A」' })
      input.setAttribute('aria-label', '回答 ' + ask.key.replace(':', ' '))
      input.dataset.saved = ''
      editor.sync = problem => {
        const text = drafts.get(id) || ''
        if (input.value !== text) input.value = text
        input.disabled = sending.has(id)
        send.disabled = input.disabled || !text.trim()
        why.textContent = problem
      }
      input.oninput = () => { drafts.set(id, input.value); update() }
      send.type = 'button'
      editor.sync('')
      send.onclick = async () => {
        const text = drafts.get(id)
        if (sending.has(id) || !text?.trim() || project !== state.project?.key) return
        sending.add(id)
        update()
        const reply = await request('duty-answer', { confirm: true, number: ask.key, question: ask.question, text }).catch(reason => reason)
        sending.delete(id)
        if (reply instanceof Error) {
          update(reply.message)
          return
        }
        drafts.delete(id)
        update('', '记下了：' + text.trim().replace(/。$/, '') + '。' + (reply.duty?.active ? '项目助理看到就照办。' : '下次打开自动值守就照办。'))
        if (project !== state.project?.key || busy) return
        generation++ // A read started before the answer must not put the question back.
        data = reply.duty
        note = { text: data?.active ? '已答复，项目助理会按你的答复继续。' : '已保存答复，下次开班接着处理。' }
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
    if (data) {
      const opening = data.starting || firstScan() && at - Date.parse(data.began) < 60000
      timer = setTimeout(load, opening ? 5000 : data.active || data.busy ? 60000 : 600000)
    }
    return !error && !lapsed
  }
  /** wrote: something of the project has just been written here, so the shift looks at the table again. */
  function load(wrote) {
    if (seen !== state.project?.key) {
      seen = state.project?.key
      expanded.clear()
      data = undefined
      note = undefined
      error = ''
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
    const labels = { 值守员代回: '已回复', 值守员定: '已作决定', 项目助理代回: '已回复', 审批人: '已审查', 项目助理定: '已作决定', 助理交付: '助理已交成果' }
    for (const [line] of [...reportItems('做了什么'), ...reportItems('替你定了')]) {
      const receipt = line.match(/^\d{4}-\d\d-\d\dT\S+ · ((?:NO\.|bug:|DB-|R-|DY-|pr:)\d+)\s*(.*?) · (项目助理代回|审批人|项目助理定|助理交付|值守员代回|值守员定)(?: · (.*))?$/)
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
  // An unanswered note from a finished shift may share an original with a live
  // Work. Keep it readable without covering the decision that can be made now.
  const past = (item, pending) => pending && item.ask && !data.active && !data.carries
  function summary(item, row, pending) {
    const old = past(item, pending)
    const source = row ? '飞书 ' + row.ref : item.key?.startsWith('pr:') ? 'PR #' + item.key.slice(3) : '值班发现' + (item.key ? ' ' + clean(item.key) : '')
    const label = old ? '上次值班留言' : item.ask ? data.active ? '值班提问' : '留给下一班' : item.lane === 'work' && !data.active ? '待接续' : item.label
    const canAnswer = item.ask && (data.active || data.carries)
    const action = canAnswer ? '回答' : pending || (item.lane === 'work' ? '进度' : item.ask ? '查看' : '核实')
    return [el('div', 'fill', el('span', 'title', old ? row.title : subject(item, row)),
      el('small', 'cut', canAnswer && pending && el('span', 'warn', pending + ' · '),
        el('span', row ? 'kind' : 'warn', source), label && ' · ' + label)),
    el('span', 'duty-action' + (canAnswer ? ' reply' : pending ? ' work-due' : ''), action)]
  }
  function matches(item, hit) {
    return hit(item.key, item.key?.replace(/^bug:/, '#'), item.title, item.label, question(item),
      item.decision?.reason, ...item.reasons, item.ask ? '值班提问' : '值班发现', item.lane === 'mine' ? '值班转来' : 'AI 在办')
  }
  function detail(item, row, pending) {
    const part = el('div', 'duty-mark duty-detail')
    const d = item.decision
    const old = past(item, pending)
    if (item.ask) {
      const options = old ? question(item) : question(item).split('\n').slice(1).join('\n').trim()
      if (d?.label && d.label !== '等你决定') part.append(el('strong', '', d.label))
      if (options) part.append(el('p', 'duty-ask', words(options)))
      if (!data.active && !data.carries) part.append(el('p', 'muted', '打开自动值守后可答复。'))
      else part.append(answer(item.ask, true))
    } else {
      if (d?.result) part.append(...result(d, !row), el('div', 'muted', '依据　' + d.evidence))
      else if (!item.reasons.length && d?.reason) part.append(el('p', '', words(d.reason)))
    }
    const compact = text => text.replace(/\s+/g, '')
    const asked = item.ask && compact(question(item)), first = item.ask && compact(question(item).split('\n')[0])
    for (const reason of new Set(item.reasons)) {
      if (item.ask && (reason.includes('问题号 ') || asked.includes(compact(reason)) ||
        [asked, first].some(text => compact(reason).endsWith(text)) && /^(待本人决定|等你决定) · /.test(reason))) continue
      part.append(el('p', '', words(reason)))
    }
    if (row && item.ask && !old) part.append(el('p', 'muted', '飞书原单 · ' + row.title))
    if (!row || data.reach) part.append(el('div', 'tools', back(), link(data.active ? '本班记录' : '交班报告', read)))
    return old ? el('details', 'duty-note', el('summary', '', '上次值班留言'), part) : part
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
        article.append(el('div', 'details', detail(item), el('div', 'flex fold-foot', el('span', 'fill'), shut(() => {
          toggle(false)
          line.focus({ preventScroll: true })
        }))))
      } else {
        expanded.delete(id)
        article.lastChild.remove()
      }
    }
    line.className = 'summary'
    line.setAttribute('aria-expanded', 'false')
    line.append(icon(item.ask ? 'question' : 'activity'), ...summary(item))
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

  const answerable = item => !!item.ask && !!(data?.active || data?.carries)
  const levelName = () => {
    if (!data?.unified && !state.board?.flowPolicy?.unified) return '需升级引擎'
    const n = data?.level || state.board?.flowPolicy?.level || 1
    return 'L' + n + ' ' + ['', '按指令办', '先确认方案', '自主交付'][n]
  }
  const status = () => !data ? '值守未连接' : data.starting ? '正在开班' : data.active ? '值守中' : data.stuck ? '开班未成功'
    : !data.ended && data.why === broken ? '值守中断' : data.ended || data.began || data.report?.length ? '已交班' : '未值守'
  function toggle() {
    const input = el('input')
    Object.assign(input, { type: 'checkbox', name: 'duty', checked: !!(data.active || data.starting),
      disabled: !!(busy || data.starting || state.stale || !data.active && data.unified === false) })
    input.setAttribute('role', 'switch')
    input.setAttribute('aria-label', '自动值守')
    input.onchange = () => flip(input.checked)
    return el('label', 'switch', input, el('span'))
  }
  function line() {
    if (error && !data) return el('div', 'flex duty-line', el('strong', 'fill', '值守状态没读到'), link('重读', load))
    if (data === undefined) return el('div', 'flex duty-line muted', '正在读取值守状态…')
    if (!data) return el('div', 'flex duty-line muted', link('值守与授权', settings), '升级项目引擎后可用')
    const latest = data.active ? data.read ? clock(data.read) + ' 巡查' : '待巡查' : data.ended ? clock(data.ended) + ' 交班' : ''
    const how = [latest, levelName()].filter(Boolean).join(' · ')
    const more = link('', settings, '值守与授权 · ' + status() + ' · ' + how)
    more.className = 'duty-more fill'
    more.append(el('i', 'signal'), el('strong', '', status()), el('span', 'cut', how), icon('right'))
    return el('div', 'flex duty-line' + (data.active ? ' running' : ''), more, toggle())
  }
  function settings() {
    const current = state.board?.flowPolicy
    const body = el('div', 'form full-page duty-page')
    const close = link('返回', () => dialog.close())
    close.prepend(icon('back'))
    body.append(el('div', 'page-head', close, el('h2', '', '值守与授权')))
    const policy = link('', configure, '助理授权')
    policy.className = 'menu-line'
    const automatic = data?.scope || current?.scope || []
    const scope = automatic.map(k => ({ todo: '待办', bug: '小 Bug', question: '提问' })[k])
    const detail = [scope.length ? '自动接 ' + scope.join('、') : '值守只提醒',
      current?.acceptance === false ? '交回即结束' : '我验收', current?.paused && '后台已暂停'].filter(Boolean).join(' · ')
    policy.append(icon('sliders'), el('div', 'fill', el('strong', '', '助理授权 · ' + levelName()), el('small', '', detail)), icon('right'))
    const summary = ['每 ' + (data?.every || current?.every || 15) + ' 分钟巡查', data?.read && '上次 ' + clock(data.read),
      data?.active && data.until && '值' + until()].filter(Boolean).join(' · ')
    body.append(el('div', 'flex', el('div', 'fill', el('h3', '', status()), el('p', 'hint', summary)), data && toggle()),
      word() || '', policy, el('p', 'hint', '值守会话关闭后停止巡查。已交办的 Work 保留进度，可单独暂停或接续。'))
    const tools = el('div', 'tools')
    if (data?.reach) tools.append(...trying('查看值守会话', () => request('duty-back'), icon('out')))
    if (state.board) tools.append(link('巡视一次', () => { dialog.close(); return patrol() }))
    if (inbox.done.length) tools.append(link('已处理 ' + inbox.done.length + ' 件', receipts))
    if (data?.active || data?.began || data?.report?.length) tools.append(link(data.active ? '本班记录' : '交班报告', read))
    body.append(tools)
    if (current?.intakeIssue) body.append(el('p', 'warn', current.intakeIssue))
    const pending = inbox.mine.filter(answerable)
    if (pending.length) body.append(el('h3', '', '待我答复 · ' + pending.length), ...pending.map(item => unlinked(item)))
    if (data?.order?.length) body.append(el('h3', '', '办理顺序'), el('ol', 'duty-order', data.order.map(item =>
      el('li', '', clean(item.key) + ' ' + item.title, item.why && el('small', '', ' ' + item.why)))))
    const recent = (data?.decisions || []).filter(item => item.title || item.reason)
    if (recent.length) body.append(el('h3', '', data.active ? '本班动态' : '上次值守'),
      ...recent.slice(0, 12).map(item => el('div', 'duty-event', el('small', '', [item.label, clean(item.key || '')].filter(Boolean).join(' · ')),
        el('p', '', item.title || item.reason), item.title && item.reason && el('p', 'hint', words(item.reason)), follow(item))))
    show(body)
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
      return el('p', 'warn', '值班断了，那个会话关了。' + (data.report?.length ? '先看交班报告，再打开开关接着值。' : '打开开关接着值。'), link('知道了', () => ask('duty-end', { confirm: true })))
    }
    if (data.asks) return el('p', 'warn', '值班会话在等你。' + said, back())
    if (data.active && data.failed) return el('p', 'warn', '飞书没读到，会自动再试。' + data.failed)
    const quiet = data.active && Math.floor((Date.now() - Date.parse(data.read || data.began)) / 60000)
    // A chat in the middle of something looks later than it was told to.
    if (quiet > Math.max(40, 2 * data.every + 10) * (data.working ? 3 : 1)) return el('p', 'warn', quiet + ' 分钟没看表了，去值班会话里看一眼。', back())
    if (data.projectStale) return el('p', 'warn', '项目委托设置待核，已暂停新交付。请核对原工作区和授权。')
    if (data.broken) return el('p', 'warn', '原授权需核对，已回到 L1。请重新保存助理授权。')
    if (note) return el('p', 'muted', note.text)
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
          item.reason && el('small', '', words(item.reason)), follow(item))))) : '',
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
      }) : !extra.length && !picked.length && (firstScan()
        ? el('p', 'muted first-scan', '正在首次巡查，完成后会在这里显示。')
        : data.active && data.failed ? word() : el('p', 'muted', '还没有动作。'))))
  }

  function sync() {
    const lineNode = node.querySelector('.duty-line')
    if (lineNode && !lineNode.contains(document.activeElement)) lineNode.replaceWith(line())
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
    node.replaceChildren(...[line(), word()].filter(Boolean))
    if (data && !firstScan() && dialog.open && dialog.querySelector('.duty-report .first-scan')) read()
    if (dialog.open && dialog.querySelector('.duty-page') && !dialog.querySelector('.duty-answer:focus-within')) {
      const y = dialog.scrollTop
      settings()
      dialog.scrollTop = y
    }
    if (held) node.querySelector(held)?.focus({ preventScroll: true })
    const signature = JSON.stringify([inbox, data?.active, data?.carries])
    if (previousInbox !== signature) {
      previousInbox = signature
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

  return { node, load, clear, sync, answerable, settings, status, marker, match, matches, subject, summary, detail, unlinked, deliveryHint, startHint, confirmHint }
}
