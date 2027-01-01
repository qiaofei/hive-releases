// Personal originals stay out of duty intake. Work only receives an explicitly selected version.
window.hiveNotebook = ({ state, el, button, icon, select, request, busy, show, dialog, field, textField, tooLong,
  categories, quickRecords, currentDraft, store, ready, linked, openWork, create, discuss, changed, useMemory }) => {
  const close = () => dialog.close()
  const head = (title, back = close) => el('div', 'page-head', button('返回', 'link', back, icon('back'), '返回'), el('h2', '', title))
  const hint = text => el('p', 'hint', text)
  const clock = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
  const entries = () => state.board?.notebook?.rows || []
  const rows = () => entries().filter(r => r.kind !== '记忆')
  const memories = () => entries().filter(r => r.kind === '记忆')
  const draft = kind => currentDraft('personal:' + state.project.path + ':' + kind)
  const pending = kind => !!draft(kind).fields[kind]?.text
  const writable = () => !state.stale && !state.project.taskCopy && !state.board?.notebook?.issue
  const identity = () => 'local:' + Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
  const description = item => [item.kind, item.ref, item.state !== item.kind && item.state, item.level === '高' && '高',
    item.due && item.due.slice(5)].filter(Boolean).join(' · ')

  function page(title, back) {
    const body = el('div', 'form full-page', head(title, back))
    const error = el('p', 'error')
    error.setAttribute('role', 'alert')
    const run = async fn => {
      error.textContent = ''
      try { await fn() }
      catch (e) {
        error.textContent = e.message
        error.scrollIntoView({ block: 'nearest' })
      }
    }
    return { body, error, run }
  }

  async function save(input, back) {
    busy(true)
    let reply
    try { reply = await request('note-save', { ...input, confirm: true }) }
    finally { busy(false) }
    state.board.notebook = reply.notebook
    const item = reply.note
    if (input.action === 'create') {
      delete draft(item.kind).fields[item.kind]
      store()
    }
    if (item.kind !== '记忆') changed(item)
    detail(reply, back)
  }

  function edit(kind, back, previous) {
    const item = previous?.note
    const memo = kind === '记忆'
    const data = item || draft(kind).fields[kind] || {}
    const key = item?.key || data.key || identity()
    const { body, error, run } = page(memo ? item ? '编辑记忆' : '新增记忆' :
      (item ? '编辑' : '记') + (kind === 'Bug' ? ' Bug' : kind), back)
    const { label, hint: prompt } = memo ? { label: '记忆内容', hint: '哪些约定值得以后引用？' } : quickRecords[categories[kind]]
    body.append(hint(memo ? '保存在本机。只有主动引用时，才会带入 Work。' :
      '仅自己可见 · ' + state.project.name + (kind === '沟通' ? '。保存不会发给同事。' : '。保存不会写入飞书。')))
    const text = textField(body, label, 'text', prompt, data.body ?? data.text, memo ? 500 : 1600, el('small'))
    let context, due, level, status
    if (!memo) {
      if (item) status = field(body, '状态', select('状态', previous.choices, data.state))
      if (['待办', 'Bug', '需求', '调研'].includes(kind)) {
        const pair = el('div', 'flex note-fields')
        if (kind !== '调研') level = field(pair, kind === 'Bug' ? '严重程度' : '优先级', select('优先级', ['高', '中', '低'], data.level || '中'))
        due = field(pair, '截止日期', Object.assign(el('input'), { type: 'date', value: data.due || '' }))
        body.append(pair)
      }
      context = textField(body, '补充说明（选填）', 'context', '已有进度、资料或复现方法', data.context, 1000)
      context.required = false
    }
    const values = () => ({ body: text.value, state: status?.value, due: due?.value, level: level?.value, context: context?.value })
    const name = item ? '保存修改' : memo ? '保存记忆' : '保存记录'
    const commit = button(name, 'primary', () => run(() => save({
      noteId: key, action: item ? 'edit' : 'create', revision: item?.fingerprint, kind, values: values()
    }, memo ? library : close)))
    const update = () => {
      commit.disabled = !text.value.trim() || !!tooLong(text) || !!(context && tooLong(context)) || !!due && !due.validity.valid
    }
    body.oninput = () => {
      update()
      if (!item) {
        const { body, ...other } = values()
        draft(kind).fields[kind] = { ...other, key, text: body }
        ready()
        store()
      }
    }
    const discard = !item && button('放弃草稿', 'link', () => {
      delete draft(kind).fields[kind]
      store()
      ready()
      back()
    })
    body.append(error, el('div', 'tools finish', discard, commit))
    update()
    show(body)
    text.focus()
  }

  function confirm(reply, back, label) {
    const item = reply.note
    const { body, error, run } = page(label, () => detail(reply, back))
    body.append(el('h3', '', item.title), hint(item.kind === '记忆' ? '归档后不再列入可选资料，已有引用不受影响。' :
      item.closed ? '重新放回本机待处理。' : '移到「已完成」。关联的 Work 仍需单独验收。'))
    const summary = !item.closed && item.kind !== '记忆' &&
      textField(body, '结果说明（选填）', 'summary', '写下处理结果', '', 600)
    body.append(error, el('div', 'tools finish', button('取消', 'secondary', () => detail(reply, back)),
      button('确认' + label, 'primary', () => run(() => save({ noteId: item.key, revision: item.fingerprint,
        action: item.closed ? 'reopen' : 'close', summary: summary?.value || '' }, back)))))
    show(body)
  }

  function detail(reply, back) {
    const item = reply.note
    const memo = item.kind === '记忆'
    const { key, ref, title, fingerprint, state: status, kind, due } = item
    const row = { key, ref, title, fingerprint, state: status, kind, due, personal: true, workRow: key, handling: 'work' }
    const work = !memo && linked(row)
    const { body, error, run } = page(memo ? '项目记忆' : '本机事项', back)
    const line = text => el('p', 'note-text', text)
    body.append(el('small', '', description(item) + (item.closed ? memo ? ' · 已归档' : ' · 已完成' : '')),
      line(item.body))
    if (item.context) body.append(el('div', 'flow-block', hint('补充说明'), line(item.context)))
    const options = el('div', 'tools')
    if (work) body.append(hint('助理按交办时的版本继续，修改本机原件不会改变委托。'),
      button('查看已有委托', 'secondary', () => run(() => openWork(work))))
    if (writable()) {
      const check = item.state === '待验证'
      const finish = item.closed ? '重新打开' : memo ? '归档记忆' : check ? '验证通过' : kindTitle(item.kind)
      if (!item.closed) options.append(button(memo ? '编辑记忆' : '编辑记录', 'link', () => edit(item.kind, () => detail(reply, back), reply)))
      if (!item.closed && check) options.append(button('退回修改', 'link', () => run(() => save({
        noteId: item.key, action: 'edit', revision: item.fingerprint, values: { ...item, state: reply.choices[1] }
      }, back))))
      options.append(button(finish, 'secondary', () => confirm(reply, back, finish)))
      if (!item.closed && memo && state.board.flowPolicy) options.append(button('引用到 Work', 'primary', () => run(() => useMemory(item.body))))
      if (!item.closed && !memo) {
        const actions = el('div', 'tools finish', button('和 AI 讨论', 'secondary', () => run(() => discuss(question(item), row))))
        if (!work && state.board.flowPolicy) actions.append(button('交给助理', 'primary', () => run(() => create({ row }))))
        body.append(actions, hint('讨论只带入标题。交办时会复制完整记录和补充说明。'))
      }
    }
    body.append(options, error, el('details', 'flow-fold', el('summary', '', '处理记录 · ' + item.entries.length),
      ...item.entries.map(e => el('div', 'duty-event', el('small', '', clock.format(new Date(e.at)) + ' · ' + e.label),
        e.summary && line(e.summary)))))
    show(body)
  }

  const kindTitle = kind => kind === '沟通' ? '关闭问题' : '标记完成'
  const question = item => '关于本机事项「' + item.title + '」，我们先讨论一下。'
  async function open(row, back = close) {
    const { body, error, run } = page(row.kind === '记忆' ? '项目记忆' : '本机事项', back)
    body.append(error)
    show(body)
    await run(async () => {
      const reply = await request('note-read', { noteId: row.key })
      if (body.isConnected && dialog.open) detail(reply, back)
    })
  }
  const card = row => {
    const item = el('article', 'item', button(row.ref + ' ' + row.title, 'summary', () => open(row),
    icon(categories[row.kind]), el('div', 'fill', el('span', 'title', row.title), el('small', 'cut', description(row))), icon('right')))
    item.dataset.kind = categories[row.kind]
    return item
  }

  function library() {
    const { body } = page('项目记忆')
    body.append(hint('本机保存，可按需引用到 Work。不会写入团队规范。'))
    if (state.board?.notebook?.issue) body.append(el('p', 'warn', state.board.notebook.issue))
    if (writable()) body.append(button('新增记忆', 'primary', () => edit('记忆', library)))
    const all = memories()
    const row = r => button(r.title, 'menu-line', () => open(r, library), icon('file'), el('strong', 'fill', r.title), icon('right'))
    if (!all.length) body.append(el('p', 'empty', '暂无项目记忆'))
    const archived = all.filter(r => r.history)
    body.append(...all.filter(r => !r.history).map(row))
    if (archived.length) body.append(el('details', 'flow-fold', el('summary', '', '已归档 · ' + archived.length), ...archived.map(row)))
    show(body)
  }
  return { card, rows, open, edit, library, question, writable, pending, memories }
}
