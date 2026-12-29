// The unattended switch, how often it looks and the five levels, on one line above the tabs. It asks for its
// own data, so it still answers while the board is being read from Lark, and it keeps one node so a redraw
// folds nothing.
window.hiveDuty = ({ state, el, icon, external, request, show, dialog }) => {
  const node = el('section', 'duty')
  node.setAttribute('aria-label', '自动值守')
  const paces = [5, 10, 15, 20, 30]
  const broken = '开班会话已关' // How the engine says that nobody ended it: the chat holding it is gone.
  let data, error = '', busy = false, open = false, table = false, note, timer, at = 0, seen, held = ''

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

  /** Asks the worker, showing `guess` meanwhile and what was there before when it fails. True when it went through.
   * A reply about a project that is no longer open is dropped, and so is one that a click has overtaken. */
  async function ask(op, args, guess) {
    const key = state.project?.key, before = data, reads = op === 'duty'
    if (!reads) {
      busy = true
      data = { ...data, ...guess }
      draw()
    }
    const reply = await request(op, args).catch(reason => reason)
    if (!reads) busy = false
    if (key !== state.project?.key) return reads || load()
    if (busy) return
    error = reply instanceof Error ? reply.message : ''
    data = error ? before : reply.duty
    at = Date.now()
    draw()
    clearTimeout(timer)
    if (data) timer = setTimeout(load, data.starting ? 5000 : data.active ? 60000 : 600000)
    return !error
  }
  function load() {
    if (seen !== state.project?.key) {
      seen = state.project?.key
      data = undefined
      note = undefined
      error = ''
      table = false
      draw()
    }
    if (!busy) return ask('duty')
  }
  window.addEventListener('focus', () => { if (state.project && Date.now() - at > 20000) load() })

  async function flip(on) {
    note = undefined
    const working = data.busy
    if (on) return ask('duty-begin', { confirm: true }, { starting: true, stuck: '', why: '' })
    if (!await ask('duty-end', { confirm: true }, { active: false })) return
    note = { text: '已交班。' + (working ? '正在做的 ' + working + ' 件停在下一个检查点，代码留着。' : '') }
    draw()
  }
  async function change(level, back = false) {
    const before = data.level, working = data.busy
    note = undefined
    if (!await ask('duty-level', { confirm: true, level }, { level })) return
    note = { text: (back ? '已撤销，回到 L' : '已切到 L') + level + (data.active ? '，马上生效。' : '，开班就照它办。') +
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

  function line() {
    if (error && !data) return el('div', 'flex duty-line', el('strong', 'fill', '自动值守的状态没读到'), link('重读', load))
    if (data === undefined) return el('div', 'flex duty-line muted', '自动值守', el('span', '', '正在读…'))
    if (!data) return el('div', 'flex duty-line muted', '自动值守', el('span', 'cut', '这个项目的 Hive 还没有，升级后可用'))
    const input = el('input')
    const on = data.active || data.starting
    Object.assign(input, { type: 'checkbox', name: 'duty', checked: on, disabled: busy || data.starting })
    input.setAttribute('role', 'switch')
    input.setAttribute('aria-label', '自动值守')
    input.onchange = () => flip(input.checked)
    const level = data.levels && 'L' + (data.level || 1)
    const how = !data.levels ? '' : data.active && !data.level ? '照原来的授权' : level + ' ' + data.levels[(data.level || 1) - 1].name
    const now = [data.starting ? '正在开班…' : !data.active ? '已关' : data.every ? '每 ' + data.every + ' 分钟' : '已开',
      data.active && data.until && until(), data.active && data.mode === 'assisted' && '协同', how].filter(Boolean).join(' · ')
    const more = el('button', 'duty-more', '自动值守', el('small', 'cut', now), icon(open ? 'up' : 'down'))
    more.type = 'button'
    more.setAttribute('aria-expanded', String(open))
    more.setAttribute('aria-label', (open ? '收起' : '展开') + '值守设置 · ' + now)
    more.onclick = () => { open = !open; draw() }
    const report = data.active ? (data.todo ? '要你做 ' + data.todo : '本班进展') : data.report.length ? '交班报告' : ''
    return el('div', 'flex duty-line', el('label', 'switch', input, el('span')), more, el('span', 'fill'), report && link(report, read))
  }

  /** The one thing worth a line right now. Trouble first, then what the last click did. */
  function word() {
    if (error) return el('p', 'bad', error)
    if (!data) return
    const said = data.said ? '它说：' + data.said : ''
    if (data.stuck) {
      const why = { waiting: '没开成班，会话停下来等你。', blocked: '没开成班，会话停下来等你。', done: '没开成班，会话已经停了。',
        closed: '没开成班，那个会话关了。' }[data.stuck] || '几分钟了还没开成班。'
      return el('p', 'warn', why + (said || '去 Orca 里看那个会话。'), link('知道了', () => ask('duty-end', { confirm: true })))
    }
    if (data.starting) return el('p', 'muted', '正在后台开一个会话来值班，约一分钟。要停，等开好再关。')
    if (!data.active && !data.ended && data.why === broken) {
      return el('p', 'warn', '值班断了，那个会话关了。打开开关接着值。', link('知道了', () => ask('duty-end', { confirm: true })))
    }
    if (data.asks) return el('p', 'warn', '值班会话在等你。' + said)
    if (data.active && data.failed) return el('p', 'warn', '飞书没读到，会自动再试。' + data.failed)
    const quiet = data.active && Math.floor((Date.now() - Date.parse(data.read || data.began)) / 60000)
    // A chat in the middle of something looks later than it was told to.
    if (quiet > Math.max(40, 2 * data.every + 10) * (data.working ? 3 : 1)) return el('p', 'warn', quiet + ' 分钟没看表了，去值班会话里看一眼。')
    if (data.broken) return el('p', 'warn', '等级记录读不出，先按 L1 办。重新点一级就好。')
    if (note) return el('p', 'muted', note.text, note.from ? link('撤销', () => change(note.from, true)) : '')
  }

  // Rows and duty refresh independently. Match the entire original so an edit clears stale advice.
  const markers = new WeakMap(), byOriginal = new Map()
  function paint(marker) {
    const fingerprint = markers.get(marker)
    const item = !error && fingerprint && data?.active && byOriginal.get(fingerprint)
    marker.hidden = !item
    marker.replaceChildren()
    if (!item) return
    if (marker.tagName === 'SPAN') marker.append(item.label + ' · ')
    else {
      marker.append(el('strong', '', item.label), '　', item.reason)
      if (item.result) marker.append(el('p', '', item.result), el('div', 'muted', '依据　' + item.evidence))
    }
  }
  function marker(row, detail = false) {
    const part = el(detail ? 'div' : 'span', 'duty-mark')
    markers.set(part, row.fingerprint)
    paint(part)
    return part
  }

  function body() {
    const parts = []
    if (data.levels) {
      parts.push(bar('多久看一次', 'duty-every', [...new Set([...paces, data.every])].sort((a, b) => a - b).map(n => [n, n + ' 分钟', '每 ' + n + ' 分钟']),
        data.every, every => { note = undefined; ask('duty-every', { confirm: true, every }, { every }) }))
      parts.push(bar('放手到', 'duty-level', data.levels.map(({ name }, i) => [i + 1, 'L' + (i + 1), 'L' + (i + 1) + ' ' + name]),
        data.active ? data.level : data.level || 1, level => change(level)))
      const more = link(table ? '收起说明' : '五级说明', () => { table = !table; draw() })
      more.setAttribute('aria-expanded', String(table))
      parts.push(el('div', 'flex duty-say', el('span', 'fill', data.active && !data.level
        ? '这一班照原来的授权办。点一级，就改成按等级。' : data.levels[(data.level || 1) - 1].say), more))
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
      if (data.order.length > 1) {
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
    [['它自己接的', 'L2 起处理归你一人的本版小 bug 和只问你的提问。已确认、验收齐全且前置已交付的本版需求，L2 先出方案，L3 起可做到提 PR，合 PR 归你。'],
      ...(data.assistant ? [['助理接手', 'L3 起自动值守会判断归你一人的待办和调研。只交本地成果，不改原单、不代签。']] : []),
      ['测和验', 'L2 起，你合了 PR，它请没做过这条的 AI 测，测过再请另一个 AI 对着你的原话验。没过的退回给你。'],
      ['每一级都问你', '改目标、范围和验收标准，业务规则，接受已知缺陷，真实客户资料和权限，删了找不回的，花钱，对外发送。'],
      ['调低', '你点名批过的照做，它自己接的停在下一个检查点，代码留着。']].map(([title, text]) =>
      el('p', 'hint', el('strong', '', title + '　'), text)))
  }

  function read() {
    const words = text => text.replace(/^\d{4}-(\d\d-\d\d)T(\d\d:\d\d)\S* · /, '$1 $2 · ').replace(/ · 问题号 \w+/, '').replace(/\bbug:(?=\d)/g, 'bug ')
      .split(/(https:\/\/[^\s<>「」。，、）]+)/gu)
      .map(part => part.startsWith('https://') ? external(part.replace(/^.*\/pull\/(\d+)$/, 'PR #$1'), part) : part)
    const close = el('button', 'icon', icon('close'))
    Object.assign(close, { type: 'button', title: '关闭', onclick: () => dialog.close() })
    close.setAttribute('aria-label', '关闭')
    const picked = data.decisions?.filter(item => ['assist', 'assisting', 'delivered', 'deferred'].includes(item.action))
    const info = [clock(data.began) + ' 开班', data.active ? data.until && '值' + until() : data.why === broken ? '断了，那个会话关了'
      : clock(data.ended || data.until * 1000) + (data.ended ? ' 交班' : ' 到点'), (data.active || data.why === broken) && data.read && '上次看表 ' + clock(data.read)]
    show(el('div', 'form duty-report', el('div', 'bar', el('h2', 'fill', data.active ? '本班进展' : '交班报告'), close),
      el('p', 'hint', info.filter(Boolean).join(' · ')),
      data.todo ? el('p', 'hint', data.active ? '要你回的、要你批的，去值班会话里说一声。' : '没回的带到下一班，打开开关再回。') : '',
      picked?.length ? el('section', '', el('h3', '', '助理接手情况'),
        el('ul', '', picked.map(item => el('li', '', item.label + ' · ' + [item.key, item.title].filter(Boolean).join(' '),
          el('small', '', words(item.result || item.reason)))))) : '',
      data.report.length ? data.report.map(({ title, lines }) => {
        const items = []
        for (const text of lines) {
          if (text.startsWith('  ')) items.at(-1)?.append(el('small', '', words(text.trim())))
          else items.push(el('li', '', words(text)))
        }
        const list = el('ul', '', items)
        return title === '查到没动的' ? el('details', '', el('summary', '', title + ' ' + items.length), list)
          : el('section', '', el('h3', '', title + ' ' + items.length), list)
      }) : el('p', 'muted', '还没有动作。')))
  }

  function draw() {
    // Keep the keyboard where it was, also past the moment the control is switched off to save.
    const now = document.activeElement
    if (node.contains(now)) held = now.name ? '[name="' + now.name + '"]' + (now.type === 'radio' ? ':checked' : '') : now.matches('.duty-more') ? '.duty-more' : ''
    else if (now !== document.body) held = ''
    byOriginal.clear()
    for (const item of data?.decisions || []) byOriginal.set(item.fingerprint, item)
    for (const part of document.querySelectorAll('.duty-mark')) paint(part)
    node.replaceChildren(...[line(), word(), open && data && el('div', 'duty-body', body())].filter(Boolean))
    if (held) node.querySelector(held)?.focus()
  }

  return { node, load, marker }
}
