// The menu is built from remembered checkouts. Discovery is reserved for
// initial load, project management, adding a repo and the settings page.
window.hiveProjects = ({ state, el, button, glyph, icon, select, request, tell, busy, top, list, footer, choose, pause, render, show, dialog, drafts, store,
  setup, openKnowledge, updatesEntry, watchUpdates }) => {
  let projects = [], installable = [], saved = [], lapsed, truncated, welcome
  const branch = p => p.branch || '当前工作区'
  const available = record => projects.find(p => p.key === record.key && p.repo === record.repo)
  const rows = repo => projects.filter(p => p.repo === repo)
  const internal = p => /^hive\/(task|check)-/.test(p.branch)
  // The same workspace on the same branch, whose Hive files may have changed since.
  const same = p => projects.find(next => ['id', 'path', 'branch', 'repo'].every(name => next[name] === p[name]))
  function update(project) {
    projects = projects.map(p => p.id === project.id ? { ...p, ...project } : p)
  }
  function remember(project) {
    const index = saved.findIndex(p => p.repo === project.repo)
    saved[index < 0 ? saved.length : index] = project
    update(project)
  }

  async function read(updates = false) {
    const data = await request('projects', updates ? { updates: true } : undefined)
    projects = data.projects
    installable = data.installable || []
    saved = data.saved
    truncated = data.truncated
    lapsed = data.lapsed
    state.pluginVersion = data.pluginVersion
    const previous = state.engine?.jobs
    state.engine = data.engine
    state.issues = data.issues || []
    const current = saved.find(p => p.key === data.selected)
    const selected = current && available(current)
    await watchUpdates?.(selected, previous)
    return selected
  }

  async function saveProjects(op, data) {
    busy(true)
    try {
      saved = (await request(op, data)).saved
    } catch (error) {
      if (error.recheck) await manage()
      throw error
    } finally {
      dialog.close()
      busy(false)
    }
  }

  function remove(record) {
    const confirm = button('移除', 'secondary bad', async () => {
      await saveProjects('forget', { key: record.key })
      for (const key of drafts.keys()) if (key.startsWith(record.repo + '\n')) drafts.delete(key)
      try { window.hiveDrafts?.(state).forget(record.repo) }
      catch { tell('项目已移除，无法核实本机草稿是否已清除。', 'warn') }
      store()
      if (state.project?.repo === record.repo) clearSelection()
      if (saved.length) management()
      else catalogue()
    })
    const note = el('p', 'warn')
    note.hidden = true
    show(el('div', 'form', el('h2', '', '移除 ' + record.name + '？'),
      el('p', 'hint', record.path), el('p', '', '将从本机快捷菜单移除并清除面板草稿。项目文件和正在运行的任务会保留。'), note,
      el('div', 'tools finish', button('取消', 'secondary', () => dialog.close()), confirm)))
    // Read behind the sheet. Not knowing must not hold up a removal.
    if (available(record)) request('duty', { id: record.id, key: record.key }).then(({ duty }) => {
      note.hidden = !(duty?.active || duty?.starting)
      note.textContent = '自动值守还开着，移除后会接着跑。要停，先切到这个项目关掉开关。'
    }, () => {})
  }

  function clearSelection() {
    Object.assign(state, { project: null, board: null, session: null, agents: [], stale: false })
  }

  function selector(project, count) {
    const trigger = button('切换项目', 'project', toggle, icon('repo'), el('strong', 'cut', project.name),
      el('small', 'cut branch', branch(project)), count != null && el('span', 'counter', count), icon('down'))
    trigger.title = project.path + ' · ' + branch(project)
    trigger.setAttribute('aria-haspopup', 'menu')
    trigger.setAttribute('aria-expanded', 'false')
    const menu = el('div', 'project-menu')
    menu.popover = 'auto'
    menu.setAttribute('role', 'menu')
    menu.setAttribute('aria-label', '已添加的项目')
    let closing = false
    trigger.onpointerdown = () => { closing = menu.matches(':popover-open') }
    function toggle() {
      if (closing || menu.matches(':popover-open')) {
        closing = false
        return menu.hidePopover()
      }
      menu.replaceChildren()
      for (const record of saved) {
        const p = available(record)
        const active = project.key === record.key
        const pick = button(record.name + ' · ' + branch(record), 'project-item', () => {
          menu.hidePopover()
          if (!p) return same(record) ? pause(same(record)) : manage()
          if (!active) return choose(p, true)
          trigger.focus()
        }, el('span', 'tick', active && icon('check')), el('span', 'fill cut', record.name),
        el('small', 'cut', p ? branch(p) : '需核对'))
        pick.title = record.path
        pick.setAttribute('role', 'menuitemradio')
        pick.setAttribute('aria-checked', String(active))
        menu.append(pick)
      }
      for (const [label, name, open] of [['添加项目', 'add', add], ['管理项目', 'list', manage]]) {
        const item = button(label, 'project-item ' + name + '-project', () => {
          menu.hidePopover()
          return open()
        }, icon(name), label + '…')
        item.setAttribute('role', 'menuitem')
        menu.append(item)
      }
      const rect = trigger.getBoundingClientRect()
      menu.style.top = (rect.bottom + 3) + 'px'
      menu.style.left = Math.max(6, rect.left) + 'px'
      menu.showPopover()
      trigger.setAttribute('aria-expanded', 'true')
      const chosen = menu.querySelector('[aria-checked=true]') || menu.firstChild
      chosen.focus()
    }
    menu.ontoggle = () => trigger.setAttribute('aria-expanded', String(menu.matches(':popover-open')))
    trigger.onkeydown = e => { if (e.key === 'ArrowDown' && !state.busy) { e.preventDefault(); toggle() } }
    menu.onkeydown = e => {
      if (e.key === 'Escape' || e.key === 'Tab') {
        menu.hidePopover()
        trigger.focus()
        return
      }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
      e.preventDefault()
      const all = [...menu.children]
      const next = all.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1)
      all[e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : (next + all.length) % all.length].focus()
    }
    return [trigger, menu]
  }

  function picker(options, project, change) {
    const names = options.map(p => [p.key, branch(p)])
    return select('开发分支', project ? names : [['', '选择分支'], ...names], project?.key || '',
      key => change(options.find(p => p.key === key)))
  }

  function confirmBranch(record, project) {
    const activate = !state.project || state.project.repo === record.repo
    const save = button('使用此分支', 'primary', async () => {
      if (activate) {
        dialog.close()
        return choose(project, true)
      }
      await saveProjects('development', { previous: record.key, id: project.id, key: project.key, confirm: true })
      management()
      tell(record.name + ' 的开发分支已设为 ' + branch(project) + '。', 'good')
    })
    show(el('div', 'form', el('h2', '', record.name + ' 使用 ' + branch(project) + ' 开发？'),
      el('p', '', activate ? (project.managed ? '将从本机共享引擎打开此分支，项目文件保持原样。' : '将运行此工作区的 Hive 工具并打开工作台。以后「引擎更新」会写入此分支。')
        : '下次打开这个项目时，将运行此工作区的 Hive 工具。当前项目保持不变。'),
      el('p', 'hint', project.path), el('div', 'tools finish', button('取消', 'secondary', () => dialog.close()), save)))
  }

  function development(project) {
    const options = rows(project.repo).filter(p => !internal(p) || p.key === project.key)
    const listed = options.some(p => p.key === project.key)
    const only = listed && options.length === 1
    const row = el('div', 'setting-row', el('span', 'fill', '开发分支', only && el('small', 'branch-hint', '在 Orca 打开别的分支后可换')))
    if (!listed || only) {
      row.append(only ? el('span', '', branch(project)) : button('重新核对', 'link', renew))
      return row
    }
    const field = picker(options, project, p => {
      field.value = project.key
      if (!state.busy && p && p.key !== project.key) confirmBranch(project, p)
    })
    row.append(field)
    return row
  }

  function begin(p) {
    welcome = p.key
    return choose(p, true)
  }

  // Shown after adding an existing or a new checkout, and in local-only mode.
  // Neither the knowledge screen nor the setup conversation needs a Lark row.
  function introduction() {
    const first = welcome === state.project.key
    if (state.board.unread) return // Lark did not answer. That is no reason to set the project up again.
    const local = !state.board.scope
    if ((!local && !first) || state.tab !== 'mine' || state.query || state.stale) return
    if (local) return el('div', 'tools local-setup', button('项目知识库', 'link', openKnowledge),
      button('配环境与飞书', 'link', setup))
    const card = el('section', 'start',
      el('div', 'flex', el('h2', 'fill', '项目已添加'),
        glyph('收起接入提示', 'close', () => { welcome = null; card.remove() })),
      el('p', 'hint', '先检查已有资料和缺项，也可以让技术负责人核对开发环境。'),
      el('div', 'tools', button('项目知识库', 'primary', openKnowledge), button('配环境与飞书', 'secondary', setup)))
    return card
  }

  async function preview(p, options = {}) {
    const target = { id: p.id, key: p.key, ...options }
    let plan
    busy(true)
    tell('正在核对安装范围…')
    try {
      plan = await request('onboard-preview', target)
      tell('')
    } finally { busy(false) }
    const cancel = button('取消', 'secondary', () => dialog.close())
    const error = el('p', 'bad')
    error.setAttribute('role', 'alert')
    const folder = el('input')
    Object.assign(folder, { value: plan.directory || 'docs', spellcheck: false, readOnly: !!plan.configured })
    folder.setAttribute('aria-label', '共享文档目录')
    const reference = el('input')
    Object.assign(reference, { value: plan.reference || '', readOnly: !!plan.optionsSet, spellcheck: false,
      placeholder: '留空沿用团队目录', maxLength: 300 })
    reference.setAttribute('aria-label', '其他参考资料目录')
    const ui = el('input')
    Object.assign(ui, { type: 'checkbox', checked: plan.ui !== false, disabled: !!plan.optionsSet })
    ui.setAttribute('aria-label', '包含界面与原型')
    const shared = el('input')
    Object.assign(shared, { type: 'checkbox', checked: !!plan.managed })
    shared.setAttribute('aria-label', '使用共享引擎')
    const selection = () => ({ managed: shared.checked, directory: folder.value.trim(), reference: reference.value.trim(), ui: ui.checked })
    const changed = () => shared.checked !== !!plan.managed || selection().directory !== (plan.directory || 'docs') ||
      selection().reference !== (plan.reference || '') || selection().ui !== (plan.ui !== false)
    const refresh = button('更新预览', 'secondary', async () => {
      error.textContent = ''
      folder.disabled = reference.disabled = ui.disabled = true
      try { await preview(p, selection()) } catch (reason) { error.textContent = reason.message }
      finally { folder.disabled = reference.disabled = false; ui.disabled = !!plan.optionsSet }
    })
    refresh.hidden = true
    shared.onchange = folder.oninput = reference.oninput = ui.onchange = () => {
      error.textContent = ''
      refresh.hidden = !changed()
      install.disabled = !refresh.hidden
    }
    const install = button('安装并添加', 'primary', async () => {
      if (install.disabled || changed()) return
      let project
      busy(true)
      try {
        const reply = await request('onboard-install', { ...target, confirm: true, stamp: plan.stamp })
        project = reply.project
      } catch (reason) {
        error.textContent = reason.message
        cancel.textContent = '关闭'
        error.append(' ', button('刷新项目列表', 'link', () => { dialog.close(); return add() }))
        install.remove()
        return
      } finally { busy(false) }
      dialog.close()
      projects.push(project)
      installable = installable.filter(next => next.id !== project.id)
      await begin(project)
    })
    const details = (label, paths) => el('details', 'identity', el('summary', '', label),
      el('ul', 'knowledge-files', paths.map(name => el('li', '', name))))
    show(el('div', 'form', el('h2', '', '为 ' + p.name + ' 安装 Hive？'),
      el('div', 'setting-list',
        el('div', 'setting-row', el('strong', 'fill', branch(p)), el('small', '', '引擎 ' + plan.version + (plan.development ? ' · 开发目录' : ''))),
        el('div', 'setting-row hint', p.path)),
      el('label', 'knowledge-check', shared, '使用共享引擎 · 试用'),
      el('p', 'hint', '启用后，新任务跟随本机兼容版。每台电脑首次使用前需打开 Hive 准备运行包。独立安装仍可用。'),
      el('label', '', '团队规范目录', folder),
      el('label', '', '其他参考资料目录（选填）', reference),
      el('label', 'knowledge-check', ui, '包含界面与原型'),
      el('p', 'hint', plan.configured || plan.optionsSet ? '已有设置会保留，接入后可在知识库中更改。' :
        '填写项目内的相对路径。所有岗位按任务选读，已有文档保留原样。'),
      plan.standards?.length > 0 && el('p', 'hint', '团队共用 · ' + plan.standards.join('、')),
      refresh,
      el('p', '', (plan.managed ? '只在这个工作区写入共享命令与 Skill 入口。' : '只在这个工作区添加引擎、岗位与技能。') +
        (plan.files.includes('workflow/config.toml') ? '创建项目配置样例。' : '沿用已有配置。') +
        (plan.knowledge.length ? '将写入以下文档或目录设置。' : plan.partial ? '请先核对已有资料，再补模板。' : '保留现有知识库。')),
      plan.knowledge.length > 0 && el('p', 'hint', plan.knowledge.join(' · ')),
      plan.kept.length > 0 && details('保留 ' + plan.kept.length + ' 项已有资料与配置', plan.kept),
      plan.ignore && el('p', 'hint', '.gitignore 增加 ' + plan.ignore.split('\n').filter(line => !line.startsWith('#')).join('、')),
      details('查看将写入的 ' + plan.files.length + ' 个文件', plan.files),
      (plan.warnings || []).map(w => el('p', 'warn', w)),
      el('p', 'hint', (plan.managed ? '安装后用已校验的本机引擎' : '安装后会运行工作区的 Hive 工具') + '，读取本机进度和已配置的飞书原单。不切分支、不写飞书、不提交。' +
        (plan.unborn ? '空仓库可以先整理知识，首次提交后再验证自动任务。' : '')),
      error, el('div', 'tools finish', cancel, install)))
  }

  async function inspect(p) {
    busy(true)
    let result
    try { result = await request('environment', { id: p.id, key: p.key, probeOnly: true }) }
    finally { busy(false) }
    const problems = (result.checks || []).filter(row => ['blocked', 'limited'].includes(row.state))
    show(el('div', 'form', el('h2', '', '本机检测 · ' + p.name),
      el('p', 'hint', branch(p) + ' · 本次只读本机配置，未运行项目脚本或连接外部服务。'),
      ...(result.issues || []).map(issue => el('p', 'warn', issue)),
      ...problems.map(row => el('div', 'field', el('strong', '', row.title), row.reason,
        row.next && el('p', 'hint', row.owner + ' · ' + row.next))),
      !problems.length && !result.issues?.length && el('p', '', '本机基础检查通过。'),
      el('div', 'tools finish', button('关闭', 'secondary', () => dialog.close()))))
  }

  function card(options, record, install = false) {
    const byBranch = name => options.find(p => p.branch === name)
    const devs = options.filter(p => /^dev\//.test(p.branch))
    let p = options.find(p => p.id === record?.id) || (record && byBranch(record.branch))
    const closed = record && !p // Its branch is not open in Orca. Another one is for the person to pick.
    if (!record) p = (state.board?.actor && byBranch('dev/' + state.board.actor)) ||
      (devs.length === 1 && devs[0]) || byBranch('dev') || byBranch('main') || options[0]
    const path = el('p', 'hint')
    const version = el('small')
    const update = next => {
      p = next
      path.textContent = (p || record).path
      version.textContent = install ? '未安装 Hive' : p?.version ? '引擎 ' + p.version : ''
      if (action) action.disabled = !p
    }
    const action = record ? button('重新确认', 'secondary', () => confirmBranch(record, p))
      : install ? button('预览安装', 'secondary', () => preview(p))
        : button('添加', 'secondary', () => begin(p))
    update(p)
    const box = el('section', 'project-card setting-list',
      el('div', 'setting-row', icon('repo'), el('strong', 'fill', record?.name || p.name), version),
      el('div', 'setting-row', el('span', 'fill', '开发分支'), picker(options, p, update)),
      el('div', 'setting-row', el('div', 'fill', path, record && el('small', 'warn', closed
        ? '原来的 ' + branch(record) + ' 没在 Orca 打开。打开后刷新，或换一条分支。' : '工作区或 Hive 配置已变，请核对后确认。')), action))
    if (install) box.append(el('div', 'setting-row', button('检测本机环境', 'link', () => inspect(p))))
    if (record) box.append(removal(record))
    return box
  }

  function removal(record, open) {
    const forget = button('移除 ' + record.name, 'link remove-project', () => remove(record), '移除')
    return el('div', 'setting-row', open, el('span', 'fill'), forget)
  }

  function managed(record) {
    const p = available(record)
    const current = state.project?.key === record.key
    if (!p) {
      const options = rows(record.repo).filter(option => !internal(option) || option.id === record.id)
      if (options.length) return card(options, record)
    }
    const partial = !p && installable.find(item => item.id === record.id && item.repo === record.repo)
    const open = partial ? button('检测本机环境', 'link', () => inspect(partial))
      : p && !current && button('切换到 ' + record.name, 'link', () => choose(p, true), '切换到此项目')
    return el('section', 'project-card setting-list',
      el('div', 'setting-row', icon('repo'), el('strong', 'fill', record.name), current && el('small', 'blue', '当前项目')),
      p ? development(p) : el('div', 'setting-row', el('span', 'fill', '开发分支'), el('span', 'muted', branch(record))),
      el('div', 'setting-row', el('div', 'fill', el('p', 'hint', record.path),
        !p && el('small', 'warn', partial ? '项目入口不完整，请先核对安装。' : '未找到工作区，请在 Orca 打开后刷新。'))),
      removal(record, open))
  }

  function header(managing) {
    state.page = managing ? 'manage' : 'projects'
    footer.replaceChildren()
    const back = () => {
      tell('')
      if (state.stale) return choose(state.project, false)
      render()
    }
    top.replaceChildren(el('div', 'bar', state.project && glyph('返回工作台', 'back', back),
      el('h1', 'fill', managing ? '管理项目' : '添加项目'),
      managing ? button('添加项目', 'link', add, icon('add'), '添加项目') : saved.length > 0 && button('管理项目', 'link', manage),
      glyph('重新查找项目', 'refresh', managing ? manage : add)))
  }

  function transfer() {
    return window.hiveTransfer?.({ el, button, request, show, dialog, busy, tell, discover: manage })
  }

  function management() {
    const offset = state.page === 'manage' ? list.scrollTop : 0
    header(true)
    list.replaceChildren(el('div', 'settings-page add-results',
      ...(state.issues || []).map(issue => el('p', 'warn', issue)),
      updatesEntry && el('div', 'setting-list', updatesEntry(manage, '返回管理项目')),
      truncated && el('p', 'warn', 'Orca 只返回了部分工作区。'), saved.map(managed), transfer()))
    list.scrollTop = offset
  }

  function catalogue() {
    header(false)
    const search = el('input')
    search.type = 'search'
    search.placeholder = '搜索项目、分支或路径'
    search.setAttribute('aria-label', '搜索项目')
    const results = el('div', 'add-results')
    const known = new Set([...projects, ...saved].map(p => p.repo))
    const fresh = installable.filter(p => !known.has(p.repo))
    const repos = [...new Set([...projects, ...fresh].map(p => p.repo))].filter(repo => !saved.some(p => p.repo === repo))
    const paint = () => {
      const query = search.value.trim().toLowerCase()
      results.replaceChildren()
      for (const repo of repos) {
        const install = !known.has(repo)
        const options = install ? fresh.filter(p => p.repo === repo) : rows(repo)
        const matches = options.filter(p => query ? [p.name, p.branch, p.path].join(' ').toLowerCase().includes(query) : !internal(p))
        if (matches.length) results.append(card(matches, null, install))
      }
      if (!results.children.length) results.append(el('p', 'hint', query ? '没有匹配的项目。' :
        projects.length && !repos.length ? '当前工作区的项目都已添加。在 Orca 打开其他项目后刷新。' :
        '在 Orca 打开本地 Git 仓库后刷新。空仓库也可以接入。'))
    }
    search.oninput = paint
    const page = el('div', 'settings-page', ...(state.issues || []).map(issue => el('p', 'warn', issue)), repos.length > 0 && el('p', 'hint', '选择日常开发分支。添加后会运行此工作区的 Hive 工具读取进度。' +
      (fresh.length ? '新项目可以先预览安装范围。' : '')),
      truncated && el('p', 'warn', 'Orca 只返回了部分工作区。'),
      (repos.length > 4 || projects.some(p => repos.includes(p.repo) && internal(p))) && search, results, transfer())
    list.replaceChildren(page)
    list.scrollTop = 0
    paint()
  }

  const add = () => discover(false, true)
  const manage = () => discover(false)
  async function discover(first, adding = false) {
    busy(true)
    let last
    try { last = await read(); tell('') }
    catch (error) {
      tell(error.message, 'bad')
      if (!state.project && !saved.length) catalogue()
      return
    } finally { busy(false) }
    if (first && last) return choose(last, false)
    const before = first && saved.find(p => p.key === lapsed)
    if (before && same(before)) return pause(same(before))
    // Never return to a removed or unverified workspace after a rescan.
    if (state.project && state.project.key !== last?.key) clearSelection()
    if (adding || !saved.length) catalogue()
    else management()
  }
  /** His click after its files changed takes the same workspace and branch as they are now. */
  async function renew() {
    const p = state.project
    busy(true)
    try { await read() } finally { busy(false) }
    return same(p) ? choose(same(p), true) : manage()
  }
  function bindings() {
    return saved.map(record => {
      const p = available(record)
      if (!p) {
        const fresh = same(record)
        return { ...record, version: fresh?.version, unavailable: fresh ? '工作区有变化，请在「管理项目」重新确认。' :
          '未找到绑定的工作区，请在 Orca 打开后重新检查。' }
      }
      if (p.taskCopy || internal(p) || !p.repo?.startsWith('git:')) return { ...p, unavailable: '请选择日常开发分支。' }
      return p
    })
  }
  return { discover, manage, remember, update, selector, development, read, introduction, renew, bindings,
    get truncated() { return truncated } }
}
