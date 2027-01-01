// The project owns the folder. Display text only, never execute HTML here or
// fetch a linked resource just because someone opened the directory.
const unsavedOverviews = new Map() // By project key. Settings are rebuilt each time they open.
window.hiveKnowledge = ({ state, el, button, icon, external, request, busy, show, dialog, assist, memory }) => {
  const node = el('section', 'knowledge')
  node.setAttribute('data-pane', 'knowledge')
  const close = () => dialog.close()
  const remote = source => /^https:\/\//i.test(source)
  const page = source => !remote(source) && /\.html?$/i.test(source)
  const project = () => [state.project?.name, state.project?.branch].filter(Boolean).join(' · ') || '当前分支'
  let data, key, pending = false
  const later = () => data.used === false ? '升级 Hive 后全队才照它用。' : ''

  function notice(kind = 'alert') {
    const p = el('p', kind === 'alert' ? 'knowledge-note bad' : 'knowledge-note good')
    p.setAttribute('role', kind)
    return p
  }

  // Keep forms intact on error. An old window must never apply its data to
  // another checkout, even if a late response arrives after settings closed.
  async function run(error, work, fields = []) {
    if (pending || state.busy || !node.isConnected) return
    const current = () => node.isConnected && key === state.project?.key
    if (!current()) {
      error.textContent = '项目已变化，请重新检查知识库。'
      return
    }
    pending = true
    busy(true)
    for (const field of fields) field.disabled = true
    error.textContent = ''
    try {
      await work(current)
    } catch (reason) {
      // The page says why the project has to be read again. A dialog covers that line.
      if (node.isConnected) error.textContent = reason.recheck && !error.closest('dialog') ? '没办成，先按上面的「重新读取」。' : reason.message
    } finally {
      for (const field of fields) field.disabled = false
      busy(false)
      pending = false
    }
  }

  async function load(refocus = false) {
    if (pending || state.busy) return
    const error = notice()
    key = state.project?.key
    const progress = el('p', 'hint', '正在检查项目知识库…')
    progress.setAttribute('role', 'status')
    const retry = button('重新检查', 'secondary', () => load(true))
    const actions = el('div', 'tools', retry, button('交给助理检查', 'link', () => assist(true)))
    actions.hidden = true
    node.replaceChildren(el('h2', '', '项目知识库'), progress, error, actions)
    await run(error, async current => {
      const reply = await request('knowledge', { action: 'check' })
      if (!current()) throw new Error('项目已变化，请重新检查。')
      data = reply.knowledge
      paint()
    })
    progress.hidden = true
    actions.hidden = !!state.stale
    if (refocus) node.querySelector('button')?.focus()
  }

  function save(change, error, fields = [], stamp = data.stamp) {
    return run(error, async current => {
      const reply = await request('knowledge', { ...change, stamp, confirm: true })
      if (!current()) throw new Error('项目已变化，请回到原分支核对写入结果。')
      data = reply.knowledge
      close()
      if (change.action === 'overview') unsavedOverviews.delete(key)
      paint(change.action === 'routine'
        ? (change.enabled ? '已启用本分支的日常维护。' : '已切回仅建议。')
        : change.action === 'set' && reply.files?.length ? '以后都用 ' + change.source + '。记在 ' + reply.files.join('、') + '，还没提交。' + later()
        : reply.files?.length ? '已更新 ' + reply.files.join('、') + '（' + project() + '），尚未提交。' : '检查完成，没有文件变化。')
      node.querySelector('button')?.focus()
    }, fields)
  }

  const finish = (label, apply) => el('div', 'tools finish',
    button('取消', 'secondary', close), button(label, 'primary', apply))
  function changeDirectory() {
    const error = notice()
    const field = el('input')
    Object.assign(field, { value: data.directory, placeholder: '例如 docs/最终文档', spellcheck: false, maxLength: 300 })
    field.setAttribute('aria-label', '共享文档目录')
    const reference = el('input')
    Object.assign(reference, { value: data.referenceSetting, placeholder: '留空沿用团队目录', spellcheck: false, maxLength: 300 })
    reference.setAttribute('aria-label', '其他参考资料目录')
    const ui = el('input')
    Object.assign(ui, { type: 'checkbox', checked: data.ui })
    ui.setAttribute('aria-label', '包含界面与原型')
    const fields = [field, reference, ui]
    const selection = () => ({ directory: field.value.trim(), reference: reference.value.trim(), ui: ui.checked })
    const preview = el('div', 'form')
    let plan
    const saveButton = button('使用此目录', 'primary', () => {
      if (!plan || saveButton.hidden) return
      return save({ action: 'use', ...selection() }, error, fields, plan.stamp)
    })
    saveButton.hidden = true
    const check = button('预览目录', 'primary', () => run(error, async current => {
      const result = await request('knowledge', { action: 'check', ...selection() })
      if (!current()) throw new Error('项目已变化，请重新检查。')
      plan = result.knowledge
      preview.replaceChildren(
        el('strong', '', plan.directory + '/ · ' + plan.standards.length + ' 个团队入口'),
        el('ul', 'knowledge-files', plan.standards.map(item =>
          el('li', '', item.title + ' · ' + (item.source === 'prototype' ? '原型合集' : item.source || item.status)))),
        ...(plan.absent || []).map(name => el('p', 'warn', '项目里没有 ' + name + '/ 这个目录。')),
        el('p', 'hint', '其他参考资料 · ' + plan.reference + '/'),
        ...[...plan.issues, ...plan.referenceIssues].map(note => el('p', 'warn', note)),
        el('p', 'hint', plan.changes.length ? '只修改 ' + project() + ' 的 ' + plan.changes.join('、') +
          '，不会移动或改写原件。更换维护范围后需要重新授权。' : '没有可保存的变更。'))
      saveButton.hidden = !plan.changes.length || plan.readOnly
      check.hidden = !saveButton.hidden
    }, fields))
    field.oninput = reference.oninput = ui.onchange = () => {
      plan = null
      error.textContent = ''
      preview.replaceChildren()
      check.hidden = false
      saveButton.hidden = true
    }
    show(el('div', 'form knowledge-sheet', el('h2', '', '团队文档设置'),
      el('label', '', '团队规范目录', field),
      el('label', '', '其他参考资料目录（选填）', reference),
      el('label', 'knowledge-check', ui, '包含界面与原型'),
      el('p', 'hint', '填写项目内的相对路径。所有岗位共用同一份清单。无界面项目可取消交互规范和原型。'),
      preview, error, el('div', 'tools finish', button('取消', 'secondary', close), check, saveButton)))
    field.focus()
  }

  function editOverview() {
    const error = notice()
    const field = el('textarea')
    Object.assign(field, { value: unsavedOverviews.get(key) ?? data.overviewEdit, rows: 5, maxLength: 400,
      placeholder: '项目服务谁？主要解决什么问题？哪些内容还在探索？',
      oninput: () => unsavedOverviews.set(key, field.value) })
    const go = () => {
      const overview = field.value.trim().replace(/\s*[\r\n]\s*/g, ' ') // The file keeps it on one line.
      if (!overview) {
        error.textContent = '请写一段概览，最多 400 字。'
        field.focus()
        return
      }
      return save({ action: 'overview', overview }, error, [field])
    }
    show(el('div', 'form knowledge-sheet', el('h2', '', '项目概览'),
      el('p', 'hint', '人和 Agent 打开知识库时会先看到这一段。只写团队可共享的内容。'),
      el('label', '', '概览正文', field), el('p', 'hint', '将更新 ' + project() + ' 的 ' + data.entry + '，保留其他段落和目录。'),
      error, finish('保存概览', go)))
    field.focus()
  }

  function init(fill = false) {
    const error = notice()
    const paths = fill ? data.missingFiles : data.files
    show(el('div', 'form knowledge-sheet',
      el('h2', '', fill ? '补齐规范模板' : data.items.length ? '创建目录导航' : '初始化项目文档'),
      el('p', '', '将在 ' + project() + ' 新建以下 ' + paths.length + ' 项内容。'),
      el('ul', 'knowledge-files', paths.map(path => el('li', '', path))),
      !fill && data.standards?.some(row => row.candidates?.length) &&
        el('p', 'hint', '同主题的候选资料会一起列出，保留待核状态。'),
      el('p', 'hint', '只新建列出的文件。已有原件请先关联，模板还需负责人补充和核实。'),
      error, finish('确认创建', () => save({ action: fill ? 'fill' : 'init' }, error))))
  }

  // Format a small Markdown subset for a narrow panel. Always offer the
  // unmodified preview as well. Text nodes only, including links and images.
  function reading(doc, title, open) {
    if (!/\.(?:md|mdx)$/i.test(doc.source) && !remote(doc.source)) return
    const lines = doc.text.split(/\r?\n/)
    if (lines.length > 1600 || !doc.text.trim()) return
    const inline = text => {
      const parts = []
      let pos = 0
      for (const match of text.matchAll(/`([^`\n]{1,256})`|\*\*([^*\n]{1,400})\*\*|!?\[([^\]\n]{1,200})\]\(([^)\n]{1,600})\)/g)) {
        const href = match[4]?.trim().replace(/^<(.*)>$/, '$1')
        const ref = href && !match[0].startsWith('!') && doc.references?.[href]
        const target = ref && data.items.find(item => item.source === ref && !remote(ref))
        parts.push(text.slice(pos, match.index), match[1] ? el('code', '', match[1]) :
          match[2] ? el('strong', '', match[2]) : target
            ? button((page(ref) ? '浏览器打开 · ' : '阅读 · ') + match[3], 'link knowledge-ref', () => open(target),
              match[3] + (page(ref) ? ' ↗' : ''))
            : el('span', 'knowledge-ref', match[3]))
        pos = match.index + match[0].length
      }
      return [...parts, text.slice(pos)]
    }
    const cells = line => line?.trim().match(/^\|.+\|$/)?.[0].slice(1, -1).split('|').map(s => s.trim())
    const view = el('article', 'knowledge-reading')
    view.tabIndex = 0
    view.setAttribute('aria-label', '文档阅读')
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim().replace(/^(?:>\s*)+/, '')
      if (!line) continue
      const heading = line.match(/^(#{1,6})\s+(.+)/)
      if (!i && heading?.[1] === '#' && heading[2] === title && lines.length > 1) continue
      const bullet = line.match(/^(?:[*+-]|\d+\.)\s+(?:\[([ xX])\]\s+)?(.+)/)
      const columns = cells(line)
      const divider = columns && cells(lines[i + 1])
      if (line.startsWith('```')) {
        const code = []
        while (++i < lines.length && !lines[i].trim().startsWith('```')) code.push(lines[i])
        view.append(el('code', 'knowledge-code', code.join('\n')))
      } else if (divider && divider.length === columns.length && divider.every(c => /^:?-+:?$/.test(c))) {
        i++
        while (i + 1 < lines.length) {
          const values = cells(lines[i + 1])
          if (!values || values.length !== columns.length) break
          i++
          const row = el('dl', 'knowledge-record')
          values.forEach((value, j) => row.append(el('dt', '', inline(columns[j])), el('dd', '', inline(value))))
          view.append(row)
        }
      } else if (heading) view.append(el('h3', heading[1].length === 1 ? 'knowledge-title' : '', inline(heading[2])))
      else if (bullet) view.append(el('p', 'knowledge-bullet', el('span', '', bullet[1] ? (bullet[1] === ' ' ? '☐' : '☑') : /^\d+/.test(line) ? line.split('.')[0] + '.' : '•'), el('span', '', inline(bullet[2]))))
      else view.append(el('p', '', inline(line)))
    }
    return view
  }

  async function preview(item, problem, progress) {
    // A prototype is for trying out, so it goes to the browser. Its source is no use to a reader.
    if (page(item.source)) {
      await run(problem, async () => {
        await request('knowledge', { action: 'open', topic: item.id })
        progress.textContent = '已在浏览器里打开 ' + item.title + '。'
      })
      return
    }
    if (remote(item.source)) progress.textContent = '正在从飞书读取原文…'
    let opened
    await run(problem, async current => {
      const { document: doc } = await request('knowledge', { action: 'show', stamp: data.stamp, topic: item.id })
      if (!current()) return
      opened = true
      // The reader for test tools numbers every line and names the document first.
      if (remote(doc.source)) doc.text = doc.text.replace(/^# (?:文档|表格) · .*\n?/, '').replace(/^〔\d+〕/gm, '')
      const error = notice()
      const body = el('pre', '', doc.text || '（原件为空）')
      body.tabIndex = 0
      body.setAttribute('aria-label', item.title + '原文')
      const open = target => preview(target, error, progress)
      const article = reading(doc, item.title, open)
      const home = data.entry !== item.source && data.items.find(row => row.source === data.entry)
      body.hidden = !!article
      const toggle = article && button('切换阅读与原文', 'link', () => {
        article.hidden = !article.hidden
        body.hidden = !article.hidden
        toggle.textContent = article.hidden ? '阅读版' : '显示原文'
      }, '显示原文')
      show(el('div', 'form knowledge-sheet',
        el('div', 'flex', el('h2', 'fill', item.title), button('关闭', 'secondary', close)),
        el('div', 'flex', remote(doc.source) ? el('div', 'fill', external('去飞书看', doc.source)) : el('p', 'fill knowledge-path', doc.source), toggle),
        doc.pathOnly ? el('p', '', '请在项目中按上方路径查看原件。') : [article, body],
        doc.truncated && el('p', 'warn', '仅显示部分内容。请在原件中查看全文。'),
        remote(doc.source) && el('p', 'hint', '飞书原件只读，内容以飞书当前版本为准。'),
        item.status === '已确认' && el('p', 'good', '已核实 · ' + item.verified),
        // For a Lark document the listing can only say that access is unknown. It has just been read.
        !remote(doc.source) && item.issues?.map(note => el('p', 'warn', note)),
        item.others?.length > 0 && button('看另外 ' + item.others.length + ' 份 · ' + item.title, 'link', () => {
          close()
          compare(item, [item.source, ...item.others])
        }, '看另外 ' + item.others.length + ' 份'),
        item.status === '待确认' && item.owner && el('div', 'flex', el('p', 'fill', '还没核实过，由' + item.owner + '定。'),
          !data.readOnly && button('交给助理检查', 'link', () => assist(true))),
        error, home && button('返回目录入口', 'link', () => open(home))))
    })
    progress.textContent = ''
    if (opened) return
    if (remote(item.source)) problem.append(' ', external('去飞书看', item.source))
    problem.scrollIntoView({ block: 'nearest' })
  }

  /** `extra(item)` adds a control beside a row. */
  function browse(items, title, extra) {
    const list = el('div', 'setting-list knowledge-list')
    const progress = notice('status')
    const error = notice()
    const rows = items.map(item => {
      const isRemote = remote(item.source)
      const entry = item.source === data.entry
      const label = isRemote ? '联网预览' : page(item.source) ? '浏览器打开' : item.kind === 'asset' ? '查看位置' : '查看'
      const type = entry ? '入口' : isRemote ? '飞书 ↗' : page(item.source) ? '浏览器打开 ↗' : ''
      const warning = ['无法访问', '可能过时', '有冲突'].includes(item.status)
      const source = isRemote ? '飞书 · 联网预览' : item.source
      const open = button(label + ' · ' + item.title, 'knowledge-item', () => {
        row.after(progress, error) // Where he clicked. The list can be longer than the page.
        return preview(item, error, progress)
      },
        icon(entry ? 'repo' : isRemote ? 'external' : item.kind === 'prototype' ? 'code' : 'file'),
        el('span', 'fill', el('strong', '', item.title), el('small', 'knowledge-path', source)),
        warning ? el('small', 'warn', item.status) : type && el('small', entry ? 'blue' : '', type))
      if (isRemote && data.readOnly) open.disabled = true
      const row = extra ? el('div', 'knowledge-choice', open, extra(item, error)) : open
      list.append(row)
      return { row, text: [item.title, item.source, item.keywords, type].join(' ').toLowerCase() }
    })
    const search = el('input')
    Object.assign(search, { type: 'search', placeholder: '搜索文件名或路径' })
    search.setAttribute('aria-label', '搜索项目文档')
    const count = el('small', '', rows.length + ' 份')
    const empty = el('p', 'hint', '没有匹配的文档。')
    empty.hidden = true
    search.oninput = () => {
      const query = search.value.trim().toLowerCase()
      let matches = 0
      for (const { row, text } of rows) {
        row.hidden = !text.includes(query)
        if (!row.hidden) matches++
      }
      count.textContent = (query ? matches + ' / ' : '') + rows.length + ' 份'
      empty.hidden = !!matches
      list.hidden = !matches
    }
    return el('section', 'form', el('div', 'flex', el('h2', 'fill', title), count),
      items.length > 0 && search, !items.length && el('p', 'hint', '此处还没有可阅读的资料。'), empty, error, progress, list)
  }

  function subpage(...content) {
    const back = button('返回团队规范', 'link', () => { paint(); node.querySelector('button')?.focus() })
    node.replaceChildren(el('div', 'tools', back), ...content)
    back.focus()
  }

  function prototypes(item) {
    const guide = data.items.find(row => row.source === item.source)
    const error = notice()
    const progress = notice('status')
    subpage(el('div', 'knowledge-intro',
      guide && button('查看原型说明', 'secondary', () => preview(guide, error, progress)),
      el('p', 'hint', '点开就在浏览器里打开。版本、试走步骤和限制看原型说明。'),
      item.issues.map(note => el('p', 'warn', note)), error, progress),
    browse(data.prototypes, '产品原型'))
  }

  /** Several files on one subject. Reading them and naming the one to go by happen in the same place. */
  function compare(item, sources) {
    const rows = sources.map(source => data.items.find(row => row.source === source)).filter(Boolean)
    subpage(el('p', 'hint', '点开看内容，选一份给全队用。别的原样留着，之后还能换。' + later()),
      browse(rows, item.title + ' · 选一份', (row, error) => row.source === item.source
        ? el('small', 'blue', '现在用的')
        : !data.readOnly && button('就用这份 · ' + row.source, 'secondary',
          () => save({ action: 'set', topic: item.id, source: row.source }, error), '就用这份')))
  }

  function standard(item, error, progress) {
    const group = item.kind === 'collection'
    const warning = ['无法访问', '可能过时', '有冲突', '待补充', '未建立'].includes(item.status)
    const choices = item.candidates || []
    const gone = item.source && item.status === '未建立'
    const label = choices.length ? '核对候选' : group ? '查看' : !item.source || gone ? '查看缺项' : remote(item.source) ? '联网预览' : '查看'
    const tag = group && item.count && !warning ? item.count + ' 份' : item.status
    const open = () => {
      if (group) return prototypes(item)
      if (choices.length) return compare(item, item.candidates)
      if (!item.source || gone || item.status === '无法访问') {
        show(el('div', 'form knowledge-sheet',
          el('div', 'flex', el('h2', 'fill', item.title), button('关闭', 'secondary', close)),
          el('p', '', item.owner + ' · ' + item.status),
          !gone && (item.source || item.status !== '无法访问') &&
            el('p', 'knowledge-path', item.source || '建议位置 ' + item.target),
          gone ? el('p', 'warn', item.source + ' 找不到了，可能被删或挪走。') : item.issues.map(note => el('p', 'warn', note)),
          !data.readOnly && el('div', 'tools', button('交给助理完善', 'secondary', () => assist(false)))))
        return
      }
      return preview(item, error, progress)
    }
    const row = button(label + ' · ' + item.title, 'knowledge-item knowledge-standard', open,
      icon(group ? 'code' : remote(item.source) ? 'external' : 'file'),
      el('strong', 'fill', item.title),
      el('small', warning ? 'warn' : tag === '已确认' ? 'good' : '', tag))
    if (remote(item.source) && data.readOnly) row.disabled = true
    return row
  }

  function routine() {
    const error = notice()
    const allowed = !data.maintenance.routine
    const label = allowed ? '启用日常维护' : '切回仅建议'
    show(el('div', 'form knowledge-sheet', el('h2', '', label),
      el('strong', '', project() + ' · ' + data.directory + '/'),
      allowed ? [
        el('p', '', '文档管理员核对依据和预览后，可在本地修订技术架构、环境规范或交互规范中的一处已有正文。'),
        el('p', '', '新增规范、产品与业务决定、验收口径、冲突、归档和删除仍需另行确认。'),
        el('p', 'hint', '仅在本机这个工作区和分支生效。不会自动启动会话、代签、提交或发布。随时可以切回仅建议。')
      ] : el('p', '', '停止本分支的日常修订授权。保留维护记录和已写入的内容。'),
      error, finish(label, () => save({ action: 'routine', enabled: allowed, careStamp: data.maintenance.stamp }, error))))
  }

  function maintenance() {
    const m = data.maintenance
    const error = notice()
    const progress = notice('status')
    const record = row => {
      const item = data.standards.find(doc => doc.id === row.topic)
      const readable = item?.source && !['无法访问', '不适用'].includes(item.status)
      const open = () => item.kind === 'collection' ? prototypes(item) : preview(item, error, progress)
      const label = readable && remote(item.source) ? '联网预览' : '查看原件'
      return el('div', 'knowledge-record-item',
        el('div', 'flex', el('strong', 'fill', row.title + ' · ' + row.action),
          readable && button(label + ' · ' + row.title, 'link', open, label)),
        el('p', '', row.change),
        el('small', 'knowledge-path', '依据 · ' + row.proof.join('、')),
        el('small', 'knowledge-path', '来源 · ' + [...row.triggers, ...row.sources].join('、')),
        row.state === 'open'
          ? el('small', row.needsOwner ? 'warn' : '', row.owner + (row.changed ? ' · 原件有变，请复核' : row.needsOwner ? ' · 需核实' : ' · 待核'))
          : el('small', '', ({ updated: '已更新', unchanged: '无需修改', withdrawn: '已撤回' })[row.state] + ' · ' + row.reason),
        el('details', 'identity', el('summary', '', '维护编号'), el('code', 'knowledge-path', row.id)))
    }
    subpage(el('section', 'form',
      el('h2', '', '文档维护'),
      el('p', 'hint', '自检、交付与复盘的建议保存在本机当前分支。文档管理员核对原件和依据，专业决定交负责人。'),
      m.warning && el('p', 'warn', m.warning),
      el('div', 'knowledge-folder flex', el('strong', 'fill', m.routine ? '日常维护已启用' : '仅建议'),
        m.available && button(m.routine ? '切回仅建议' : '启用日常维护', 'link', routine)),
      el('h3', '', '待处理的建议 · ' + m.pending.length), error, progress,
      m.pending.length ? el('div', 'setting-list', m.pending.map(record)) : el('p', 'hint', '现在没有。标着「待确认」的规范不在这里，点开那份看由谁定。'),
      m.history.length > 0 && el('details', 'identity', el('summary', '', '最近处理 · ' + m.history.length),
        el('div', 'setting-list', m.history.map(record))),
      !data.readOnly && el('div', 'tools', button('交给文档管理员', 'primary', () => assist('maintain')),
        button('交给助理检查', 'secondary', () => assist(true)))))
  }

  function paint(message = '') {
    const status = notice('status')
    status.textContent = message
    const error = notice()
    const progress = notice('status')
    const m = data.maintenance
    const home = data.items.find(row => row.source === data.entry)
    const settings = !data.readOnly
    const refs = () => subpage(el('div', 'knowledge-intro', el('p', 'knowledge-path', data.reference + '/'),
      data.referenceIssues.map(note => el('p', 'warn', note))), browse(data.referenceItems, '其他参考资料'))
    node.replaceChildren(
      el('div', 'knowledge-intro',
        el('div', 'tools', el('h2', 'fill', '团队规范'), button('重新检查', 'link', () => load(true))),
        el('div', 'knowledge-folder flex', icon('repo'), el('strong', 'fill', data.directory + '/'),
          settings && button('更换目录', 'link', changeDirectory)),
        el('p', 'hint', '全员共用，按任务选读。' + (data.ui ? '涉及界面时请对照规范和原型。' : '当前项目不涉及界面。')),
        data.readOnly && el('p', 'warn', '当前知识库只读。'),
        data.files.length > 0 && settings && !data.items.length && button('初始化知识库', 'primary', () => init())),
      status, ...data.issues.map(text => el('p', 'warn', text)), error, progress,
      el('div', 'setting-list knowledge-list', data.standards.map(item => standard(item, error, progress))),
      el('div', 'setting-list knowledge-list',
        memory && button('项目记忆', 'knowledge-item', memory, icon('file'),
          el('strong', 'fill', '项目记忆'), el('small', '', '仅自己可见')),
        button('其他参考资料', 'knowledge-item', refs, icon('repo'),
          el('span', 'fill', el('strong', '', '其他参考资料'), el('small', 'knowledge-path', data.reference + '/')),
          el('small', '', '按需查看')),
        !data.readOnly && button('文档维护', 'knowledge-item', maintenance, icon('file'),
          el('strong', 'fill', '文档维护'), el('small', m.warning || m.pending.length ? 'warn' : '',
            m.warning ? '请检查' : m.pending.length ? m.pending.length + ' 项待核' : m.routine ? '日常维护' : '仅建议'))),
      m.warning ? el('p', 'warn', m.warning) : '',
      el('div', 'knowledge-intro',
        data.overview && el('details', 'identity', el('summary', '', '项目概览'), el('p', '', data.overview)),
        el('div', 'tools', home && button('项目导航', 'link', () => preview(home, error, progress)),
          settings && typeof data.overviewEdit === 'string' &&
            button(data.overviewEdit ? '编辑概览' : '填写概览', 'link', editOverview),
          settings && data.files.length > 0 && data.items.length > 0 && button('创建目录导航', 'link', () => init()),
          settings && data.items.length > 0 && data.missingFiles.length > 0 && button('补齐规范模板', 'link', () => init(true))),
        settings && el('div', 'tools', button('交给助理完善', 'secondary', () => assist(false)),
          button('交给助理检查', 'link', () => assist(true)))))
  }

  return { node, load }
}
