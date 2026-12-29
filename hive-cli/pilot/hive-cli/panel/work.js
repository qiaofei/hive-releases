// Each click re-reads its original. Work text is always plain, including links and commands.
window.hiveWork = ({ state, el, button, icon, group, request, show, dialog, busy, tell, render, taskTools, waiting }) => {
  const clock = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
  const close = () => dialog.close()
  const checked = label => {
    const field = el('input')
    field.type = 'checkbox'
    field.name = 'checked'
    field.value = 'yes'
    return el('label', 'work-check', field, label)
  }

  async function load(message = '') {
    const board = state.board
    busy(true)
    try {
      const { work } = await request('work')
      if (board !== state.board) return
      board.work = work
      if (message) tell(message, 'good')
    } catch (error) {
      if (board === state.board) {
        board.work = { ...board.work, stale: true, warnings: ['本机进展未刷新。' + error.message] }
        tell(message + ' 请刷新核对本机进展。', 'warn')
      }
    } finally {
      busy(false)
      if (board === state.board && state.page === 'desk') render()
    }
  }

  function reclaim(detail, holder) {
    const { item } = detail
    const reason = el('textarea')
    Object.assign(reason, { maxLength: 360, rows: 2, placeholder: '例如，在原会话确认已停，原表未提交' })
    reason.setAttribute('aria-label', '核实依据')
    const stopped = checked('我已核实原执行者停止，查清了在途结果')
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    stopped.onchange = reason.oninput = () => { error.textContent = '' }
    const commit = button('确认接回', 'primary', async () => {
      if (!stopped.querySelector('input').checked || !reason.value.trim()) {
        error.textContent = '请先核实并填写依据。'
        return
      }
      busy(true)
      try {
        const reply = await request('work-reclaim', { workId: item.id, rev: item.rev, seen: item.stamp, stopped: true,
          confirm: true, evidence: reason.value.trim() })
        close()
        await load(reply.message)
      } catch (e) {
        error.textContent = e.message + ' 请重新查看交接单。'
        commit.remove()
      } finally { busy(false) }
    })
    holder.replaceChildren(el('h3', '', '接回本地委托'), el('p', 'hint', '接回后，原会话不能再续记。本操作不会停进程、写原单或重新派工。'),
      el('label', '', '核实依据', reason), stopped, error, el('div', 'tools finish', button('取消', 'secondary', close), commit))
    reason.focus()
  }

  function paper(title, text, detail) {
    const sheet = el('textarea', 'work-paper')
    sheet.setAttribute('aria-label', title)
    sheet.readOnly = true
    sheet.value = text
    sheet.setSelectionRange(0, 0)
    const status = el('p', 'hint', '含本机路径和工作摘要，转交前请核实接收范围。')
    status.setAttribute('role', 'status')
    const copy = button('复制' + title, 'primary', async () => {
      try {
        await navigator.clipboard.writeText(text)
        status.textContent = '已复制。换会话时先核对原授权和在途工作。'
      } catch {
        sheet.focus()
        sheet.select()
        status.textContent = '已选中，请用系统复制快捷键。'
      }
    })
    const actions = el('div', 'tools finish')
    if (detail?.item.rev && !detail.item.closed && !detail.working && !state.stale) {
      actions.append(button('本人接回', 'link', () => reclaim(detail, actions.parentElement)), el('span', 'fill'))
    }
    const go = detail && back(detail.item)
    if (go) actions.append(go)
    actions.append(button('关闭', 'secondary', close), copy)
    show(el('div', 'form work-detail', el('h2', '', title),
      detail?.session && el('p', detail.attention ? 'warn' : 'hint', detail.session),
      detail?.warnings?.length ? el('p', 'warn', detail.warnings.join(' ')) : null,
      sheet, status, el('div', 'form', actions)))
    sheet.scrollTop = 0
    dialog.scrollTop = 0
  }

  async function open(row) {
    busy(true)
    try {
      const detail = await request('work-detail', { workId: row.id })
      Object.assign(row, detail.item, { session: detail.session, attention: detail.attention || detail.item.attention })
      busy(false)
      render()
      paper('交接单', detail.document, detail)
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
  const back = row => row.reach && !state.stale && button('回到会话 · ' + row.title, 'link', () => visit(row), '回到会话')

  function summary(work, rows) {
    const chunks = ['# Hive 本机工作进展', '    项目 · ' + state.project.name.replace(/\s+/g, ' '),
      '清单读取时间 · ' + (work.captured || '待核对'), work.coverage,
      '只读快照，记录不代表授权。先核实原件、版本和在途结果，结果不明不重做。',
      ...work.warnings, '共列出 ' + rows.length + ' 条。核对时在当前项目用 ' + work.command + ' show <完整编号> 查看原件位置。']
    for (const row of rows) {
      chunks.push('    ' + [row.id, row.title, row.status, row.owner, row.updated, row.session].filter(Boolean).join(' · ') +
        '\n    ' + row.summary + '\n    下一步 · ' + row.next)
    }
    paper('进展摘要', chunks.join('\n\n') + '\n')
  }

  function linked(original) {
    return state.board.work?.rows?.find(r => r.id === original.workId && !r.closed)
  }

  function card(row) {
    const original = state.board.rows.find(r => r.workId === row.id)
    const tone = row.attention ? 'warn' : row.closed ? 'good' : 'blue'
    const label = button('查看交接单 · ' + row.title, 'work-open', () => open(row),
      el('div', 'work-info', el('strong', 'fill', row.title), el('span', tone, row.status)),
      original && el('p', 'work-summary', original.title),
      original && row.version && original.fingerprint !== row.version && el('p', 'warn', '原单有变化，请核对'),
      el('p', 'work-summary', row.summary),
      row.session && el('p', tone, row.session),
      el('p', 'work-summary muted', '下一步 · ' + row.next),
      el('div', 'flex', el('small', 'fill', [row.kind, row.owner, row.updated && clock.format(new Date(row.updated))].filter(Boolean).join(' · ')),
        el('span', 'work-link', '交接单', icon('out'))))
    const name = row.id.startsWith('dev:') && row.id.slice(4)
    const tools = name && !state.stale && !row.closed && state.board.local.some(s => s.startsWith(name) && /^\s+→/.test(s.slice(name.length)))
    return el('div', 'job work-entry', label, back(row), tools && waiting(name), tools && taskTools(null, name))
  }

  function renderList(list, query) {
    const work = state.board.work
    if (!work) return 0
    const rows = (work.rows || []).filter(r => [r.title, r.id, r.status, r.summary, r.owner, r.kind, r.next, r.session]
      .join(' ').toLowerCase().includes(query))
    const urgent = rows.filter(r => r.attention)
    const active = rows.filter(r => !r.attention && !r.closed)
    const closed = rows.filter(r => !r.attention && r.closed)
    const bar = el('div', 'tools work-bar', el('strong', 'fill', '本机工作'),
      button('刷新本机进展', 'link', () => load(), icon('refresh'), '刷新进展'),
      rows.length > 0 && button('查看进展摘要', 'link', () => summary(work, rows), '进展摘要'))
    list.append(bar)
    for (const msg of work.warnings) list.append(el('p', 'work-alert warn', msg))
    if (!work.unavailable) {
      list.append(el('details', 'work-scope',
        el('summary', '', '同仓各工作区 · 未纳入的工作与恢复范围'),
        el('p', '', work.coverage || '本机记录未读全。'),
        el('p', '', '记录数可能包含同一原单的不同工作。仅在刷新时查看，打开交接单会重查原件。不会自动重启。'),
        el('p', '', '自由交办和终端 /hive 需接单人登记，不能保证防重。旧版值守、其他机器和手动命令需另查。')))
      if (work.legacy) list.append(el('p', 'work-alert warn', '旧版引擎。工作台可登记，值守防重和完整续记请先同步引擎。'))
    }
    for (const [label, batch] of [['需核对', urgent], ['在办和等待', active], ['近七天交件', closed]]) {
      if (batch.length) list.append(group(label, batch.map(card), Boolean(query)))
    }
    return rows.length
  }

  function notice(list) {
    const work = state.board.work
    if (!work) return
    const count = work.rows?.filter(row => row.attention).length
    if (!count && !work.warnings.length) return
    list.append(button('查看本机待核工作', 'work-alert work-notice', () => {
      state.tab = 'work'
      state.searching = false
      state.query = ''
      render()
      list.scrollTop = 0
    }, icon('activity'), el('span', 'fill', count ? count + ' 条本机工作需核对' : '本机进度未读全'), '查看进展'))
  }
  return { load, renderList, notice, checked, linked, open }
}
