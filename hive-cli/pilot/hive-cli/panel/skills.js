// Skill content stays out of the roster, board and model drafts. Only the selected
// document is fetched, and all previews (including imported Markdown) are plain text.
const unsaved = new Map() // By Skill, '' for a new one. Settings are rebuilt each time they open.
window.hiveSkills = ({ state, el, button, select, request, busy, show, dialog }) => {
  const node = el('section', 'skill-library')
  node.setAttribute('data-pane', 'skills')
  const controls = new Map()
  const close = () => dialog.close()
  const custom = skill => skill.source === 'custom'
  const candidate = skill => skill.source === 'pick' || skill.source === 'local'
  const assigned = (skill, id) => Object.hasOwn(skill.roles || {}, id)
  const advised = skill => skill.recommended || []
  const pending = skill => skill.missing ? [] : advised(skill).filter(id => !assigned(skill, id) && !skill.declined?.includes(id))
  const free = skill => [...controls.keys()].filter(id => !assigned(skill, id))
  const names = ids => ids.map(id => controls.get(id)?.role.label || id).join('、')
  const source = { builtin: '内置', custom: '自定义', package: '我的', pick: '推荐', local: '本机已有' }
  // Short labels for the English descriptions. Keep the installed metadata in the reader.
  const titles = new Map([
    ['ambition-upgrade', '从目标、深度和范围三个角度改进任务方案。'],
    ['frontend-design', '为新界面或改版确定视觉风格、排版和交互细节。'],
    ['research-for-me', '实现前调研业界做法，记录决策依据和来源。']
  ])
  const summary = skill => (skill.source === 'builtin' && !skill.missing && titles.get(skill.name)) || skill.description
  const roleNames = skill => names(Object.keys(skill.roles || {}))
  const modeNames = { manual: '点名才用', auto: '按需使用' }
  const retry = () => button('重新读取', 'link', refresh)
  let data, problem = '', active = 'builtin'
  const alert = () => {
    const error = el('p', 'bad skill-error')
    error.setAttribute('role', 'alert')
    return error
  }

  // A failed or stale write keeps the open sheet and its inputs. In particular,
  // never resubmit an edit against a newer version without the user seeing it.
  async function run(error, action, fields = [], progress = '') {
    if (state.busy) return
    busy(true)
    fields.forEach(field => { field.disabled = true })
    error.replaceChildren(...(progress ? [el('span', 'muted', progress)] : []))
    try {
      await action()
      error.replaceChildren()
    } catch (reason) { error.replaceChildren(reason.message) }
    finally {
      fields.forEach(field => { field.disabled = false })
      busy(false)
    }
  }

  function paint() {
    for (const entry of controls.values()) renderControl(entry)
    if (!data) {
      node.replaceChildren(el('div', 'flex', el('p', 'warn fill', problem || '正在读取 Skills…'), problem && !state.stale && retry()))
      return
    }
    results()
    notices.replaceChildren()
    if (data.warning) notices.append(el('p', 'warn', data.warning))
    node.replaceChildren(toolbar, notices, search, categories, groups)
  }

  async function refresh() {
    busy(true)
    try {
      data = await request('skills')
      problem = ''
    } catch (error) {
      data = undefined
      problem = error.recheck ? '没读到 Skills。' : error.message // The page has already said why, with the way on.
    } finally { busy(false) }
    paint()
  }

  async function save(change) {
    data = await request('skill-save', { confirm: true, stamp: data.stamp, change })
    if (change.action === 'save' || change.action === 'install') {
      active = 'mine'
      search.value = ''
    }
    paint()
  }
  const read = skill => request('skill-read', { stamp: data.stamp, skill: skill.id })

  function filter(update) {
    const input = el('input')
    input.type = 'search'
    input.value = ''
    input.placeholder = '搜索名称、用途或岗位'
    input.setAttribute('aria-label', '搜索 Skills')
    input.oninput = () => update()
    return input
  }
  function matches(skill, query) {
    const roles = [...advised(skill), ...Object.keys(skill.roles || {})]
    return [skill.name, skill.title, summary(skill), skill.description, skill.origin, names(roles),
      ...roles.map(id => controls.get(id)?.role.title)].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  }

  function control(role, label) {
    let entry = controls.get(role.id)
    if (!entry) {
      entry = { role, box: el('div', 'role-skills'), count: el('small', 'skill-count') }
      controls.set(role.id, entry)
    }
    entry.role = role
    label?.append(entry.count)
    renderControl(entry)
    return entry.box
  }
  function renderControl({ role, box, count }) {
    const selected = data?.skills.filter(skill => assigned(skill, role.id)) || []
    count.hidden = !selected.length
    count.replaceChildren(selected.length + ' 个 Skill')
    if (!data) {
      box.replaceChildren(el('span', 'hint', problem || '正在读取 Skills…'), retry())
      return
    }
    const manage = button('配置' + role.label + '的 Skills', 'link', () => assign(role), selected.length ? '管理' : '＋ 添加')
    box.replaceChildren(el('div', 'flex', el('strong', 'fill', 'Skills'), manage),
      ...selected.map(skill => el('div', 'flex', el('span', 'fill', skill.name),
        el('small', skill.missing ? 'warn' : '', skill.missing ? '未安装' : modeNames[skill.roles[role.id]]))))
  }

  function assign(role, query = '') {
    const list = el('div', 'setting-list')
    const error = alert()
    const input = filter(draw)
    input.value = query
    const done = button('完成', 'secondary', close)
    function row(skill) {
      const bound = assigned(skill, role.id) && skill.roles[role.id]
      const recommended = advised(skill).includes(role.id)
      const change = mode => run(error, async () => {
        await save({ action: 'bind', skill: skill.id, role: role.id, mode })
        draw()
      }, [input])
      const mode = bound && !skill.missing
        ? select(skill.name + ' 使用方式', Object.entries(modeNames), bound, value => {
          mode.value = bound // Show a new selection only after the write succeeds.
          return change(value)
        })
        : el('small', '', [source[skill.source], skill.origin, modeNames[bound || skill.mode]].filter(Boolean).join(' · '))
      const action = candidate(skill) ? previewButton(skill, error, role, input)
        : bound ? button('移除 ' + skill.name, 'link', () => change(''), '移除')
          : button('添加 ' + skill.name, 'secondary', () => change(skill.mode), '添加')
      return el('div', 'skill-choice',
        el('div', 'flex', el('strong', 'fill', skill.name), action),
        el('p', skill.missing ? 'warn' : 'hint', summary(skill)),
        el('div', 'tools', recommended && el('small', 'skill-advice', '适合本岗'), mode))
    }
    function draw() {
      const ranking = data.ranking?.[role.id] || []
      const rank = skill => {
        if (assigned(skill, role.id)) return -1
        if (!advised(skill).includes(role.id)) return ranking.length + (candidate(skill) ? 2 : 1)
        const index = ranking.indexOf(skill.name)
        return index === -1 ? ranking.length : index
      }
      const available = [...data.skills, ...(data.picks || []), ...(data.local || [])]
        .filter(skill => !skill.existing && (!skill.missing || assigned(skill, role.id)) && matches(skill, input.value))
        .sort((a, b) => rank(a) - rank(b))
      list.replaceChildren(...(available.length ? available.map(row) : [
        el('p', 'setting-row hint', input.value ? '没有匹配的 Skill。' : '可以先在「Skills」中新建或导入。')
      ]))
    }
    draw()
    show(el('div', 'form skill-sheet', el('div', 'flex', el('h2', 'fill', role.label + ' · Skills'), done),
      el('p', 'hint', '已添加和适合本岗的排在前面。按需使用是岗位遇到合适的活就自己用，点名才用要你开口。改动立即保存，新会话生效。'),
      data.warning && el('p', 'warn', data.warning),
      input, error, list))
  }

  function edit(skill = {}, body = '', imported = false) {
    const form = el('form', 'skill-sheet')
    form.onsubmit = event => event.preventDefault()
    const kept = !imported && unsaved.get(skill.id || '')
    const field = (key, label, value, placeholder, rows) => {
      const input = el(rows ? 'textarea' : 'input')
      Object.assign(input, { name: key, value: kept?.[key] ?? (value || ''), placeholder, required: true, ...(rows && { rows }) })
      input.setAttribute('aria-label', label)
      form.append(el('label', '', label, input))
      return input
    }
    const used = skill.id && roleNames(skill)
    form.append(el('h2', '', imported ? '导入 Skill' : skill.id ? '编辑 Skill' : '新建 Skill'))
    if (imported) form.append(el('p', 'hint', '请核对内容。只导入名称、用途和正文，不导入脚本、其他配置或引用文件。'))
    const name = field('name', '名称', skill.name, '例如，移动端验收规范')
    const description = field('description', '用途', skill.description, '什么情况下用，解决什么问题')
    const content = field('body', '正文', body, '写下岗位需要遵循的步骤和判断标准，支持 Markdown。', 9)
    const error = alert()
    const fields = [name, description, content]
    if (!imported) form.oninput = () => unsaved.set(skill.id || '', Object.fromEntries(fields.map(input => [input.name, input.value])))
    const submit = button('保存 Skill', 'primary', () => {
      if (!form.reportValidity()) return
      return run(error, async () => {
        await save({ action: 'save', skill: skill.id || '', name: name.value.trim(),
          description: description.value.trim(), body: content.value })
        if (!imported) unsaved.delete(skill.id || '')
        close()
      }, fields)
    })
    form.append(el('p', 'hint', used ? '保存后，' + used + '将一同使用新版本。' : '保存后点开它，用「分给岗位」挑谁来用。'),
      error, el('div', 'tools finish', button('取消', 'secondary', close), submit))
    show(form)
  }

  function remove(skill) {
    const error = alert()
    const used = roleNames(skill)
    const note = custom(skill) ? '将从本机技能库永久删除。' : '仅删除本项目技能库中的副本，原文件保留。'
    show(el('div', 'form skill-sheet', el('h2', '', '删除「' + skill.name + '」？'),
      el('p', '', note + (used ? '以下岗位也会移除这项配置。' : '')),
      used && el('strong', '', used), error, el('div', 'tools finish',
        button('取消', 'secondary', close),
        button('确认删除', 'primary skill-delete', () => run(error, async () => {
          await save({ action: 'delete', skill: skill.id })
          close()
        })))))
  }

  // Use only simple top-level metadata as editable defaults. Never pass paths,
  // arbitrary front matter (e.g. hooks), or companion files to the worker.
  async function importFile(file) {
    if (file.size > 80 * 1024) throw new Error('请选择 80 KiB 以内的 SKILL.md 文件。正文最多 64 KiB。')
    const text = (await file.text()).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
    if (/[\0\uFFFD]/.test(text)) throw new Error('请选择 UTF-8 编码的 Markdown 文本。')
    const header = /^---[ \t]*\n([\s\S]*?)\n---[ \t]*(?:\n|$)/.exec(text)
    if (!header && /^---[ \t]*\n/.test(text)) throw new Error('SKILL.md 的开头配置缺少结尾的 ---。')
    const lines = header ? header[1].split('\n') : []
    const field = key => {
      const index = lines.findIndex(line => line.startsWith(key + ':'))
      if (index < 0) return ''
      const value = lines[index].slice(key.length + 1).trim()
      if (/^[>|][-+]?$/.test(value)) {
        const parts = []
        for (const line of lines.slice(index + 1)) {
          if (/^\S/.test(line)) break
          if (line.trim()) parts.push(line.trim())
        }
        return parts.join(' ')
      }
      if (value.startsWith('"')) {
        try { return JSON.parse(value) } catch { return value }
      }
      return value.replace(/^'(.*)'$/, '$1')
    }
    const body = header ? text.slice(header[0].length).replace(/^\n/, '') : text
    if (node.isConnected) edit({ name: field('name'), description: field('description') }, body, true)
  }

  function provenance(skill) {
    if (!skill.origin) return
    const commit = skill.commit && skill.commit.slice(0, 10)
    const origin = [skill.origin, skill.repo && skill.repo + (commit ? '@' + commit : '')].filter(Boolean).join(' · ')
    const note = el('div', 'skill-source', origin,
      skill.files && el('span', '', ' · ' + skill.files + ' 个文件'),
      skill.scripts > 0 && el('span', 'warn', ' · 含 ' + skill.scripts + ' 个脚本'))
    note.title = skill.commit || origin
    return note
  }

  // Only an explicit preview fetches remote text. An install then names just the
  // reviewed entry and chosen roles, never a URL, path or unverified document.
  function previewButton(skill, error, role, input) {
    const remote = skill.source === 'pick'
    const label = remote ? '联网预览' : '查看原文'
    return button(label + ' ' + skill.name, 'secondary', () => run(error, async () => {
      const { raw } = await read(skill)
      const back = role ? () => assign(role, input.value) : close
      const sheet = el('div', 'form skill-sheet skill-preview',
        el('div', 'flex', el('h2', 'fill', skill.name), button(role ? '返回岗位' : '关闭', 'secondary', back)),
        provenance(skill), el('pre', '', raw))
      if (!skill.existing) offerInstall(skill, role, sheet, back)
      else sheet.append(el('p', 'hint', '库里已有同名 Skill，保留原有内容。'))
      show(sheet)
    }, input ? [input] : [], remote ? '正在从 GitHub 读取原文…' : '正在读取原文…'), label)
  }

  function offerInstall(skill, role, sheet, back) {
    const remote = skill.source === 'pick'
    sheet.append(el('p', 'hint', remote
      ? '确认后下载并校验固定版本的文件。加入时不会运行脚本，使用前请核对内容和引用。'
      : '只收录 SKILL.md 正文，不复制脚本或附件。本机原文件保留。'))
    const error = alert()
    const fields = []
    const selected = () => role ? [role.id] : fields.filter(field => field.checked).map(field => field.value)
    const ok = button('加入我的', 'primary', () => run(error, async () => {
      await save({ action: 'install', skill: skill.id, roles: selected() })
      back()
    }, fields, remote ? '正在下载并校验…' : '正在加入…'))
    const caption = count => {
      const text = count ? '加入并分配' : '加入我的'
      ok.replaceChildren(text)
      ok.setAttribute('aria-label', text)
    }
    if (role) {
      sheet.append(el('p', '', '加入「我的」并分配给' + role.label + '，' + modeNames[skill.mode] + '。'))
      caption(1)
    } else {
      const status = el('summary')
      const render = () => {
        const count = selected().length
        status.replaceChildren(count ? '已选 ' + count + ' 个岗位 · ' + modeNames[skill.mode] : '同时分配岗位（可选）')
        caption(count)
      }
      sheet.append(el('details', 'skill-roles', status, ticks(skill, [...controls.keys()], fields, render)))
      render()
    }
    sheet.append(error, el('div', 'tools finish', ok))
  }

  /** Boxes to tick for these roles, the suggested ones first. They are added to `fields`. */
  function ticks(skill, ids, fields, changed) {
    const suggested = advised(skill).filter(id => ids.includes(id))
    const choice = id => {
      const field = el('input')
      Object.assign(field, { type: 'checkbox', value: id, name: 'install-' + id, onchange: changed })
      fields.push(field)
      return el('label', 'flex', field, names([id]), suggested.includes(id) && el('small', 'blue', '建议'))
    }
    return [suggested.length > 0 && button('选中建议岗位', 'link', () => {
      for (const field of fields) if (suggested.includes(field.value)) field.checked = true
      changed()
    }), el('div', 'skill-checks', [...suggested, ...ids.filter(id => !suggested.includes(id))].map(choice))]
  }

  function hand(skill) {
    const error = alert(), fields = []
    const picked = () => fields.filter(field => field.checked).map(field => field.value)
    const ok = button('分给岗位', 'primary', () => run(error, async () => {
      await save({ action: 'assign', skill: skill.id, roles: picked() })
      close()
      results(skill.id)
    }, fields))
    const render = () => { ok.disabled = !picked().length }
    show(el('div', 'form skill-sheet', el('h2', '', '把「' + skill.name + '」分给哪些岗位？'),
      el('p', 'hint', modeNames[skill.mode] + '。只影响本机这个项目，新会话生效。'),
      el('div', 'skill-roles', ticks(skill, free(skill), fields, render)),
      error, el('div', 'tools finish', button('取消', 'secondary', close), ok)))
    render()
  }

  function recommend(one) {
    const rows = one ? [one] : data.skills.filter(item => pending(item).length)
    const error = alert()
    const change = one ? { action: 'assign', skill: one.id, roles: pending(one) } : { action: 'recommend', skill: '' }
    const action = button('确认分配', 'primary', () => run(error, async () => {
      await save(change)
      close()
    }))
    show(el('div', 'form skill-sheet', el('h2', '', '按建议分配 ' + rows.length + ' 项 Skill？'),
      el('p', 'hint', '仅补齐以下已收录 Skill 的岗位。保留已有配置和使用方式，不下载其他 Skill。'),
      el('div', 'setting-list', rows.map(item => el('div', 'skill-choice',
        el('div', 'flex', el('strong', 'fill', item.name), el('small', '', modeNames[item.mode])),
        el('p', 'hint', names(pending(item)))))),
      error, el('div', 'tools finish', button('取消', 'secondary', close), action)))
  }

  function documentRow(skill) {
    const used = roleNames(skill)
    const advice = names(advised(skill))
    const title = el('summary', '', el('span', 'fill', el('strong', '', skill.name),
      el('small', 'skill-description', summary(skill)),
      advice && el('small', 'skill-recommendation', '建议 · ' + advice)),
      skill.missing ? el('small', 'warn', '未安装') : skill.broken ? el('small', 'warn', '来源损坏')
        : skill.existing ? el('small', 'counter', '已收录') : used && el('small', 'counter', Object.keys(skill.roles).length + ' 岗'))
    const details = el('details', 'pref-fold skill-doc', title, provenance(skill),
      !candidate(skill) && el('p', 'pref-note', used ? '使用岗位 · ' + used : '尚未分配岗位'))
    if (skill.missing) return details
    if (skill.broken) details.append(el('p', 'warn pref-note', '来源记录损坏，正文还能用，附件无法核实。可删除后重新加入。'))
    const error = alert()
    if (candidate(skill)) {
      details.append(el('div', 'tools pref-note', previewButton(skill, error),
        skill.existing && button('查看同名条目 ' + skill.name, 'link', () => jump(skill.existing), '查看同名条目')), error)
      return details
    }
    const view = button('查看 ' + skill.name + ' 原文', 'link', () => run(error, async () => {
      const { raw } = await read(skill)
      show(el('div', 'form skill-sheet',
        el('div', 'flex', el('h2', 'fill', skill.name), button('关闭', 'secondary', close)), el('pre', '', raw)))
    }), '查看原文')
    details.append(el('div', 'tools pref-note', view,
      free(skill).length > 0 && button('把 ' + skill.name + ' 分给岗位', 'link', () => hand(skill), '分给岗位'),
      pending(skill).length > 0 && button('按建议分配 ' + skill.name, 'link', () => recommend(skill), '按建议分配'),
      custom(skill) && button('编辑 ' + skill.name, 'link', () => run(error, async () => edit(skill, (await read(skill)).body)), '编辑'),
      skill.source !== 'builtin' && button('删除 ' + skill.name, 'link skill-delete', () => remove(skill), '删除')), error)
    return details
  }

  function jump(id) {
    const found = data.skills.find(skill => skill.id === id)
    if (!found) return
    active = found.source === 'builtin' ? 'builtin' : 'mine'
    search.value = ''
    results(id)
  }

  function results(reveal) {
    const sections = []
    const query = search.value.trim()
    const tabs = [
      ['builtin', '内置', data.skills.filter(skill => skill.source === 'builtin'), '当前分支没有安装内置 Skill。'],
      ['pick', '推荐', data.picks || [], '当前没有推荐。'],
      ['mine', '我的', data.skills.filter(skill => skill.source !== 'builtin'), '还没有自己的 Skill。可新建、导入，或从推荐和本机已有中加入。'],
      ['local', '本机已有', data.local || [], '没有发现可收录的本机 Skill。']
    ]
    categories.replaceChildren()
    let target
    for (const [id, label, all, empty] of tabs) {
      const tab = button(label, '', () => {
        active = id
        search.value = ''
        results()
      }, label, el('small', '', String(all.length)))
      tab.setAttribute('aria-pressed', String(!query && active === id))
      categories.append(tab)
      if (!query && active !== id) continue
      const items = query ? all.filter(skill => matches(skill, query)) : all
      if (!items.length && query) continue
      const hint = id === 'pick' ? '点「联网预览」才从 GitHub 读取原文。确认加入后下载固定版本。'
        : id === 'local' ? '查看原文后可加入「我的」。只收录本机 Claude 和 Codex 的 Skill 正文，原文件不变。' : ''
      const rows = items.map(skill => {
        const row = documentRow(skill)
        if (skill.id === reveal) {
          row.open = true
          target = row.querySelector('summary')
        }
        return row
      })
      sections.push(el('section', 'form', query && el('h2', '', label, el('small', '', String(items.length))),
        hint && items.length > 0 && el('p', 'hint', hint),
        rows.length ? el('div', 'setting-list', rows) : el('p', 'hint', empty)))
    }
    const count = data.skills.filter(skill => pending(skill).length).length
    if (!query && count && (active === 'builtin' || active === 'mine')) {
      sections.unshift(el('div', 'flex skill-bulk', el('span', 'fill', '已收录的 ' + count + ' 项可补齐岗位'),
        button('按建议分配已收录的 Skills', 'link', () => recommend(), '按建议分配')))
    }
    groups.replaceChildren(...(sections.length ? sections : [el('p', 'empty', '没有匹配的 Skill。')]))
    target?.focus()
  }

  const categories = el('div', 'skill-categories')
  categories.setAttribute('role', 'group')
  categories.setAttribute('aria-label', '技能分类')
  const groups = el('div', 'skill-groups')
  const notices = el('div', 'skill-notices')
  const search = filter(results)
  const file = el('input')
  const issue = alert()
  Object.assign(file, { type: 'file', accept: '.md,text/markdown', hidden: true })
  file.onchange = () => {
    const selected = file.files[0]
    file.value = ''
    if (selected) return run(issue, () => importFile(selected))
  }
  const toolbar = el('div', 'form skill-actions', el('div', 'tools', el('h2', 'fill', '技能库'),
    file, button('导入 SKILL.md', 'secondary', () => file.click()), button('新建 Skill', 'primary', () => edit())),
    el('p', 'hint', '内置的已默认分好，可到「岗位管理」逐岗改或移除，只影响本机这个项目。分给哪个岗位，就只有那个岗位用，不影响你平时会话里的 Skill。'), issue)
  return { node, control, load: () => data ? undefined : refresh() }
}
